"""Temporary report checking against the user's accessible knowledge base."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import json
import logging
import re
import shutil
import tempfile
import threading
import time
import unicodedata
import uuid
from typing import Any
from datetime import datetime, timezone
from zipfile import BadZipFile, ZipFile

import fitz
from decouple import config
from docx import Document as WordDocument
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.opc.constants import CONTENT_TYPE as CT, RELATIONSHIP_TYPE as RT
from docx.opc.packuri import PackURI
from docx.opc.part import XmlPart
from docx.enum.text import WD_COLOR_INDEX
from docx.text.run import Run

from kotaemon.loaders.mineru_reader import MinerUReader
from ktem.api.services.common import app_settings_for_user, primary_file_index
from ktem.index.file.access import list_accessible_sources
from ktem.llms.manager import llms
from ktem.api import task_store


MAX_REVIEW_BYTES = 50 * 1024 * 1024
MAX_PDF_PAGES = 300
MAX_DOCX_UNCOMPRESSED_BYTES = 300 * 1024 * 1024
MAX_REVIEW_ITEMS = 100
IMAGE_REVIEW_FORMATS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}
ANNOTATABLE_REVIEW_TYPES = {".pdf", ".docx"}
REVIEW_TTL_SECONDS = 2 * 60 * 60

review_jobs: dict[str, dict[str, Any]] = {}
review_jobs_lock = threading.Lock()
logger = logging.getLogger(__name__)


def cleanup_expired_reviews(now: float | None = None) -> None:
    current = datetime.fromtimestamp(now, timezone.utc) if now is not None else None
    for item in task_store.list_expired(current):
        with review_jobs_lock:
            review_jobs.pop(item["id"], None)
        directory = item["payload"].get("directory")
        if directory:
            shutil.rmtree(directory, ignore_errors=True)
            if Path(directory).exists():
                continue
        task_store.delete(item["id"])


def get_review_job(job_id: str, user_id: str) -> dict[str, Any] | None:
    cleanup_expired_reviews()
    persisted = task_store.get(job_id, user_id, "review")
    if persisted:
        job = persisted["payload"]
        job.update({"owner_id": user_id, "id": job_id})
        job.setdefault("created_at", datetime.fromisoformat(persisted["created_at"]).timestamp())
        if persisted["state"] == "interrupted":
            job["status"] = "服务中断"
        with review_jobs_lock:
            cached = review_jobs.get(job_id)
            if cached and cached.get("segments"):
                job["segments"] = cached["segments"]
            elif job.get("source_ready") and job.get("segments_path"):
                try:
                    job["segments"] = json.loads(
                        Path(job["segments_path"]).read_text(encoding="utf-8")
                    )
                except (OSError, json.JSONDecodeError):
                    job["source_ready"] = False
            review_jobs[job_id] = deepcopy(job)
        return deepcopy(job)
    return None


def _set_review_job(job_id: str, **updates: Any) -> None:
    with review_jobs_lock:
        if job_id in review_jobs:
            review_jobs[job_id].update(updates)
            job = review_jobs[job_id]
        else:
            job = None
    persisted = task_store.get_by_id(job_id, "review")
    if persisted:
        if job is not None:
            job.update(updates)
        else:
            job = persisted["payload"]
            job.update(updates)
        # Keep temporary OCR text and extracted segments in the worker process
        # only. The original upload remains available in its expiring temp folder.
        durable = {
            key: value for key, value in job.items()
            if key not in {"owner_id", "segments", "created_at"}
        }
        durable["source_ready"] = bool(job.get("segments"))
        if job.get("segments"):
            segments_path = Path(job["directory"]) / "segments.json"
            temporary_path = segments_path.with_suffix(".json.tmp")
            temporary_path.write_text(
                json.dumps(job["segments"], ensure_ascii=False),
                encoding="utf-8",
            )
            temporary_path.replace(segments_path)
            durable["segments_path"] = str(segments_path)
        state = {"完成": "complete", "失败": "failed"}.get(durable["status"], "running")
        task_store.update(job_id, persisted["owner_id"], state, durable)


def _product_name_matches(report_identity: str, source_name: str) -> bool:
    ignored = {
        "说明书", "说明文档", "使用说明", "用户手册", "设备说明", "产品说明",
        "参数说明", "技术说明", "报告", "文档", "文件", "图片", "产品", "设备",
    }
    filename_terms = re.findall(r"[\u3400-\u9fff]{3,}", report_identity)
    source = Path(source_name).stem
    for term in filename_terms:
        for start in range(len(term)):
            for end in range(len(term), start + 2, -1):
                shared = term[start:end]
                if shared not in ignored and shared in source:
                    return True
    return False


def _safe_json(content: str) -> Any:
    content = content.strip()
    fence = chr(96) * 3
    if content.startswith(fence):
        content = re.sub(r"^" + fence + r"(?:json)?\s*|\s*" + fence + r"$", "", content, flags=re.I)
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}|\[.*\]", content, flags=re.S)
        if not match:
            raise ValueError("模型没有返回有效的结构化结果。")
        return json.loads(match.group(0))


def _llm_content(model_id: str, prompt: str) -> str:
    model = llms.get(model_id)
    if model is None:
        raise ValueError("所选聊天模型不可用。")
    from openai import APITimeoutError

    response = None
    for attempt in range(2):
        try:
            response = model(prompt, timeout=180)
            break
        except APITimeoutError as error:
            if attempt == 1:
                raise ValueError("模型请求超时，临时文件内容已保留，请稍后重试核验。") from error
            time.sleep(1)
    content = getattr(response, "content", "")
    if not isinstance(content, str) or not content.strip():
        raise ValueError("聊天模型没有返回内容。")
    return content


def _docx_segments(path: Path) -> list[dict[str, Any]]:
    document = WordDocument(path)
    segments: list[dict[str, Any]] = []
    for paragraph_index, paragraph in enumerate(document.paragraphs):
        if paragraph.text.strip():
            segments.append({
                "id": f"p{paragraph_index}",
                "kind": "paragraph",
                "paragraph_index": paragraph_index,
                "text": paragraph.text,
            })
    for table_index, table in enumerate(document.tables):
        for row_index, row in enumerate(table.rows):
            for cell_index, cell in enumerate(row.cells):
                for paragraph_index, paragraph in enumerate(cell.paragraphs):
                    if paragraph.text.strip():
                        segments.append({
                            "id": f"t{table_index}r{row_index}c{cell_index}p{paragraph_index}",
                            "kind": "table_cell",
                            "table_index": table_index,
                            "row_index": row_index,
                            "cell_index": cell_index,
                            "paragraph_index": paragraph_index,
                            "text": paragraph.text,
                        })
    return segments


def _pdf_segments(path: Path) -> list[dict[str, Any]]:
    document = fitz.open(path)
    try:
        if document.needs_pass:
            raise ValueError("PDF 已加密，请先解除保护后再上传核验。")
        if len(document) > MAX_PDF_PAGES:
            raise ValueError(f"PDF 超过 {MAX_PDF_PAGES} 页的核验上限。")
        segments = []
        for page_index, page in enumerate(document):
            text = page.get_text("text").strip()
            if text:
                segments.append({
                    "id": f"page{page_index + 1}",
                    "kind": "pdf_page",
                    "page_index": page_index,
                    "page": page_index + 1,
                    "text": text,
                })
    finally:
        document.close()
    if not segments:
        raise ValueError("PDF 没有可选取的文本层，暂时无法精确定位扫描件中的参数。")
    return segments


def extract_review_segments(
    path: Path,
    progress_callback=None,
) -> list[dict[str, Any]]:
    if path.suffix.lower() == ".pdf":
        return _pdf_segments(path)
    if path.suffix.lower() == ".docx":
        return _docx_segments(path)
    if path.suffix.lower() in IMAGE_REVIEW_FORMATS:
        if not config("MINERU_TOKEN", default=""):
            raise ValueError("图片识别服务尚未配置，请联系管理员配置 MinerU。")
        try:
            documents = MinerUReader().load_data(
                path,
                progress_callback=progress_callback,
            )
        except Exception as error:
            logger.warning("Review image OCR failed (%s)", type(error).__name__)
            raise ValueError("图片文字识别失败，请检查图片清晰度或稍后重试。") from error
        segments = []
        for document in documents:
            # Keep complete lines and group neighboring lines so table headings and
            # values remain available to the parameter extractor together.
            lines = document.text.strip().splitlines()
            start = 0
            while start < len(lines):
                end = start + 1
                size = len(lines[start])
                while end < len(lines) and size + len(lines[end]) + 1 <= 5000:
                    size += len(lines[end]) + 1
                    end += 1
                segments.append({
                    "id": f"image-{len(segments) + 1}",
                    "kind": "image_ocr",
                    "line_start": start + 1,
                    "text": "\n".join(lines[start:end]),
                })
                start = end
        if not segments:
            raise ValueError("图片中没有识别到可核验的文字。")
        return segments
    raise ValueError("临时核验支持 PDF、DOCX、PNG、JPEG 和 WebP。")


def _validate_docx_archive(path: Path) -> None:
    try:
        with ZipFile(path) as archive:
            total_size = sum(item.file_size for item in archive.infolist())
            if total_size > MAX_DOCX_UNCOMPRESSED_BYTES:
                raise ValueError("DOCX 解压内容超过允许大小。")
            if "word/document.xml" not in archive.namelist():
                raise ValueError("上传文件不是有效的 DOCX 文档。")
    except BadZipFile as error:
        raise ValueError("上传文件不是有效的 DOCX 文档。") from error


def _extract_report_parameters(model_id: str, segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    candidates = [segment for segment in segments if re.search(r"\d", segment["text"])]
    if not candidates:
        return []

    extracted: list[dict[str, Any]] = []
    for offset in range(0, len(candidates), 4):
        batch = candidates[offset : offset + 4]
        prompt = (
            "你是医疗设备技术报告的参数抽取器。只提取可能与产品规格核对的技术参数，"
            "例如重量、尺寸、压力、流量、电压、功率、温度、型号和范围。忽略日期、页码、编号和一般叙述中的数字。"
            "不要推断或改写原值。\n"
            "对每项返回 segment_id、name、reported_value、model_context 和 quote。"
            "quote 必须是包含参数名和数值的最短原文连续片段，逐字来自该段。没有可信参数时返回空数组。\n"
            "只返回 JSON，格式为 {\"parameters\":[...]}。\n\n"
            + json.dumps(
                [{"segment_id": item["id"], "text": item["text"][:1800]} for item in batch],
                ensure_ascii=False,
            )
        )
        response = _safe_json(_llm_content(model_id, prompt))
        for item in response.get("parameters", []) if isinstance(response, dict) else []:
            if not isinstance(item, dict):
                continue
            segment = next((entry for entry in batch if entry["id"] == item.get("segment_id")), None)
            quote = str(item.get("quote", "")).strip()
            value = str(item.get("reported_value", "")).strip()
            name = str(item.get("name", "")).strip()
            if not segment or not quote or not value or not name:
                continue
            if quote not in segment["text"] or value not in quote:
                continue
            start = segment["text"].find(quote)
            value_start = segment["text"].find(value, start, start + len(quote))
            if segment["kind"] == "image_ocr":
                segment = {
                    **segment,
                    "line_start": segment["line_start"] + segment["text"].count("\n", 0, value_start),
                }
            extracted.append({
                "id": f"parameter-{len(extracted) + 1}",
                "name": name[:120],
                "reported_value": value[:100],
                "model_context": str(item.get("model_context", ""))[:160],
                "quote": quote[:500],
                "segment_id": segment["id"],
                "start": start,
                "end": start + len(quote),
                "value_start": value_start,
                "value_end": value_start + len(value),
                "segment": segment,
            })
            if len(extracted) >= MAX_REVIEW_ITEMS:
                return extracted
    return extracted


def _resolve_authoritative_values(
    model_id: str,
    parameters: list[dict[str, Any]],
    documents_by_parameter: dict[str, list[Any]],
) -> dict[str, list[dict[str, Any]]]:
    evidence_by_id: dict[str, dict[str, Any]] = {}
    parameter_inputs = []
    for parameter in parameters:
        evidence = []
        for index, document in enumerate(documents_by_parameter.get(parameter["id"], [])[:3]):
            metadata = document.metadata or {}
            evidence_id = f'{parameter["id"]}:{index}'
            source = {
                "evidence_id": evidence_id,
                "source": str(metadata.get("file_name") or metadata.get("source") or "知识库文档"),
                "file_id": metadata.get("file_id"),
                "page": metadata.get("page_label"),
                "text": str(document.text or "")[:1400],
            }
            evidence_by_id[evidence_id] = source
            evidence.append(source)
        parameter_inputs.append({
            "parameter_id": parameter["id"],
            "parameter": parameter["name"],
            "reported_value": parameter["reported_value"],
            "model_context": parameter["model_context"],
            "knowledge_evidence": evidence,
        })

    if not any(item["knowledge_evidence"] for item in parameter_inputs):
        return {parameter["id"]: [] for parameter in parameters}

    prompt = (
        "你是知识库参数依据提取器。报告中的参数不是知识库依据。"
        "只从每项对应的 knowledge_evidence 中提取名称和适用型号相符的值。"
        "每个依据必须包含 evidence_id、value 和 quote。value 逐字保留单位、范围、公差。"
        "quote 必须是包含参数名和 value 的原文连续摘录。没有可靠依据时返回空数组。"
        "不要用通用知识补全。只返回 JSON，格式为 {\"parameters\":[{\"parameter_id\":\"...\",\"references\":[...]}]}。\n\n"
        + json.dumps({"items": parameter_inputs}, ensure_ascii=False)
    )
    response = _safe_json(_llm_content(model_id, prompt))
    resolved = {parameter["id"]: [] for parameter in parameters}
    items = response.get("parameters", []) if isinstance(response, dict) else []
    for item in items:
        if not isinstance(item, dict) or item.get("parameter_id") not in resolved:
            continue
        parameter_id = item["parameter_id"]
        for reference in item.get("references", [])[:8]:
            if not isinstance(reference, dict):
                continue
            evidence_id = str(reference.get("evidence_id", ""))
            quote = str(reference.get("quote", "")).strip()
            value = str(reference.get("value", "")).strip()
            source = evidence_by_id.get(evidence_id)
            if not source or not quote or not value:
                continue
            if quote not in source["text"] or value not in quote:
                continue
            resolved[parameter_id].append({
                "source": source["source"],
                "file_id": source["file_id"],
                "page": source["page"],
                "value": value,
                "quote": quote,
            })
    return resolved


_QUANTITY_PATTERN = re.compile(
    r"(?P<number>[+-]?\d+(?:[.,]\d+)?)\s*"
    r"(?P<unit>转/分|mpa|kpa|bar|rpm|英寸|inches|inch|kg|公斤|千克|mg|毫克|ml|毫升|mm|毫米|"
    r"cm|厘米|pa|g|克|m|米|l|升|°c|℃|c|v|伏|w|瓦|a|%)?",
    re.IGNORECASE,
)
_UNITS = {
    "kg": ("mass", 1.0), "公斤": ("mass", 1.0), "千克": ("mass", 1.0),
    "g": ("mass", 0.001), "克": ("mass", 0.001), "mg": ("mass", 0.000001),
    "毫克": ("mass", 0.000001), "mm": ("length", 0.001), "毫米": ("length", 0.001),
    "cm": ("length", 0.01), "厘米": ("length", 0.01), "m": ("length", 1.0), "米": ("length", 1.0),
    "ml": ("volume", 0.001), "毫升": ("volume", 0.001), "l": ("volume", 1.0), "升": ("volume", 1.0),
    "英寸": ("length", 0.0254), "inch": ("length", 0.0254), "inches": ("length", 0.0254),
    "pa": ("pressure", 0.001), "kpa": ("pressure", 1.0), "mpa": ("pressure", 1000.0),
    "bar": ("pressure", 100.0), "°c": ("temperature", 1.0), "℃": ("temperature", 1.0), "c": ("temperature", 1.0),
    "v": ("voltage", 1.0), "伏": ("voltage", 1.0), "w": ("power", 1.0), "瓦": ("power", 1.0),
    "a": ("current", 1.0), "rpm": ("rotation", 1.0), "转/分": ("rotation", 1.0),
    "%": ("ratio", 1.0),
}


def _value_interval(expression: str) -> tuple[str | None, float, float] | None:
    normalized = unicodedata.normalize("NFKC", expression).replace("−", "-")
    normalized = normalized.replace("+/-", "±")
    normalized = re.sub(r"(?<=\d)\s*-\s*(?=\d)", "–", normalized)
    matches = list(_QUANTITY_PATTERN.finditer(normalized))
    if not matches:
        return None
    for index, match in enumerate(matches):
        stop = matches[index + 1].start() if index + 1 < len(matches) else len(normalized)
        suffix = normalized[match.end() : stop].strip().lower()
        if re.search(r"[a-z\u4e00-\u9fff°]", suffix) and suffix not in {"to", "至", "到"}:
            return None
    quantities = []
    for match in matches:
        unit = (match.group("unit") or "").lower()
        raw_number = match.group("number")
        if re.fullmatch(r"\d{1,3}(?:,\d{3})+", raw_number):
            raw_number = raw_number.replace(",", "")
        else:
            raw_number = raw_number.replace(",", ".")
        number = float(raw_number)
        quantities.append((number, unit))
    # Discard unrelated digits before a value only when an expression includes one unit.
    unit_positions = [index for index, (_, unit) in enumerate(quantities) if unit]
    if not unit_positions:
        quantities = quantities[-2:] if len(quantities) > 2 else quantities
        unit = ""
    else:
        first_unit = unit_positions[0]
        start = first_unit
        if first_unit > 0 and len(matches) > 1:
            connector = normalized[matches[first_unit - 1].end() : matches[first_unit].start()]
            if re.search(r"[±+\-–—~至到]", connector):
                start = first_unit - 1
        quantities = quantities[start : start + 2]
        unit = next((item_unit for _, item_unit in quantities if item_unit), "")
        quantities = [(number, item_unit or unit) for number, item_unit in quantities]

    dimensions = []
    values = []
    for number, item_unit in quantities:
        definition = _UNITS.get(item_unit)
        if item_unit and not definition:
            return None
        dimensions.append(definition[0] if definition else "")
        values.append(number * definition[1] if definition else number)
    if len(set(dimensions)) > 1:
        return None
    dimension = dimensions[0] if dimensions else ""
    between = normalized[matches[0].end() : matches[1].start()] if len(matches) > 1 else ""
    if len(values) >= 2 and ("±" in between or "+/-" in between):
        return dimension, values[0] - abs(values[1]), values[0] + abs(values[1])
    if len(values) >= 2 and re.search(r"[-–—~至到]", between):
        return dimension, min(values[0], values[1]), max(values[0], values[1])
    if len(values) != 1:
        return None
    return dimension, values[0], values[0]


def _compare_values(report_value: str, references: list[dict[str, Any]]) -> tuple[str, str]:
    parsed_report = _value_interval(report_value)
    parsed_references = [(item, _value_interval(item["value"])) for item in references]
    parsed_references = [(item, value) for item, value in parsed_references if value]
    if not parsed_report or not parsed_references:
        return "无法确认", "报告值或知识库值的单位/范围无法安全解析。"
    dimensions = {value[0] for _, value in parsed_references}
    if len(dimensions) > 1 or parsed_report[0] not in dimensions:
        return "无法确认", "报告与知识库的单位类型不一致或缺少单位。"

    ranges = {(round(value[1], 9), round(value[2], 9)) for _, value in parsed_references}
    if len(ranges) > 1:
        return "知识库依据冲突", "可访问的知识库片段给出了不同的参数值或允许范围。"
    expected = parsed_references[0][1]
    if parsed_report[1] >= expected[1] - 1e-9 and parsed_report[2] <= expected[2] + 1e-9:
        return "匹配", "报告数值位于知识库给出的范围内。"
    return "不一致", "报告中的数值超出知识库给出的范围。"


def _parameter_result(parameter: dict[str, Any], references: list[dict[str, Any]]) -> dict[str, Any]:
    if not references:
        status, reason = "未找到依据", "当前可访问的知识库片段中没有找到可核验的参数依据。"
    else:
        status, reason = _compare_values(parameter["reported_value"], references)
    source = parameter["segment"]
    location = {
        key: value for key, value in source.items()
        if key not in {"text"}
    }
    return {
        "id": parameter["id"],
        "name": parameter["name"],
        "reported_value": parameter["reported_value"],
        "model_context": parameter["model_context"],
        "quote": parameter["quote"],
        "status": status,
        "reason": reason,
        "location": location,
        "references": references,
        "annotation_applied": False,
    }


def _summary(model_id: str, segments: list[dict[str, Any]]) -> str:
    text = "\n".join(segment["text"] for segment in segments)
    prompt = (
        "请用中文概括报告主题、主要设备型号和关键内容。只依据原文，不评论参数是否正确，控制在 5 条以内。\n\n"
        + text[:18000]
    )
    return _llm_content(model_id, prompt).strip()[:4000]


def _docx_add_comment(document, run, comment_text: str, comment_id: int) -> None:
    comments_rel = next(
        (rel for rel in document.part.rels.values() if rel.reltype == RT.COMMENTS),
        None,
    )
    if comments_rel:
        comments_part = comments_rel.target_part
        comments_root = comments_part.element
    else:
        comments_root = parse_xml(
            f'<w:comments {nsdecls("w")}></w:comments>'
        )
        comments_part = XmlPart(
            PackURI("/word/comments.xml"),
            CT.WML_COMMENTS,
            comments_root,
            document.part.package,
        )
        document.part.relate_to(comments_part, RT.COMMENTS)

    comment = OxmlElement("w:comment")
    comment.set(qn("w:id"), str(comment_id))
    comment.set(qn("w:author"), "康尚知识问答助手")
    comment.set(qn("w:initials"), "康尚")
    comment_paragraph = OxmlElement("w:p")
    comment_run = OxmlElement("w:r")
    comment_text_node = OxmlElement("w:t")
    comment_text_node.text = comment_text
    comment_run.append(comment_text_node)
    comment_paragraph.append(comment_run)
    comment.append(comment_paragraph)
    comments_root.append(comment)

    start = OxmlElement("w:commentRangeStart")
    start.set(qn("w:id"), str(comment_id))
    end = OxmlElement("w:commentRangeEnd")
    end.set(qn("w:id"), str(comment_id))
    reference_run = OxmlElement("w:r")
    reference = OxmlElement("w:commentReference")
    reference.set(qn("w:id"), str(comment_id))
    reference_run.append(reference)

    run_element = run._r
    run_element.addprevious(start)
    run_element.addnext(end)
    end.addnext(reference_run)


def _split_and_highlight_run(
    document, paragraph, quote: str, comment_text: str, comment_id: int
) -> bool:
    if paragraph.text.count(quote) != 1:
        return False
    matches = []
    for run in paragraph.runs:
        start = run.text.find(quote)
        if start >= 0:
            matches.append((run, start))
    if len(matches) != 1:
        return False

    run, start = matches[0]
    original = run.text
    end = start + len(quote)
    pieces = [original[:start], original[start:end], original[end:]]
    replacement_runs = []
    marked_element = None
    for piece_index, piece in enumerate(pieces):
        if not piece:
            continue
        run_element = OxmlElement("w:r")
        if run._r.rPr is not None:
            run_element.append(deepcopy(run._r.rPr))
        if piece_index == 1:
            marked_element = run_element
        text_node = OxmlElement("w:t")
        text_node.set(qn("xml:space"), "preserve")
        text_node.text = piece
        run_element.append(text_node)
        run._r.addprevious(run_element)
        replacement_runs.append(run_element)
    run._r.getparent().remove(run._r)
    marked = marked_element
    if marked is None:
        return False
    marked_run = Run(marked, paragraph)
    marked_run.font.highlight_color = WD_COLOR_INDEX.YELLOW
    _docx_add_comment(document, marked_run, comment_text, comment_id)
    return True


def annotate_docx(source_path: Path, output_path: Path, findings: list[dict[str, Any]]) -> int:
    document = WordDocument(source_path)
    applied = 0
    comments_rel = next(
        (rel for rel in document.part.rels.values() if rel.reltype == RT.COMMENTS),
        None,
    )
    existing_ids = (
        [int(item.get(qn("w:id"))) for item in comments_rel.target_part.element.findall(qn("w:comment"))]
        if comments_rel else []
    )
    comment_id = max(existing_ids, default=-1) + 1
    for finding in findings:
        if finding["status"] != "不一致":
            continue
        location = finding["location"]
        if location["kind"] == "paragraph":
            paragraph = document.paragraphs[location["paragraph_index"]]
        else:
            cell = document.tables[location["table_index"]].cell(
                location["row_index"], location["cell_index"]
            )
            paragraph = cell.paragraphs[location["paragraph_index"]]
        reference = finding["references"][0]
        note = f"知识库依据：{reference['value']}。来源：{reference['source']}"
        if reference.get("page"):
            note += f"，第 {reference['page']} 页"
        note += "。请核对后修改。"
        if _split_and_highlight_run(
            document, paragraph, finding["reported_value"], note, comment_id
        ):
            finding["annotation_applied"] = True
            applied += 1
            comment_id += 1
    document.save(output_path)
    return applied


def annotate_pdf(source_path: Path, output_path: Path, findings: list[dict[str, Any]]) -> int:
    document = fitz.open(source_path)
    try:
        applied = 0
        for finding in findings:
            if finding["status"] != "不一致":
                continue
            page_index = finding["location"]["page_index"]
            page = document[page_index]
            matches = page.search_for(finding["reported_value"], quads=True)
            if len(matches) != 1:
                continue
            reference = finding["references"][0]
            note = f"知识库依据：{reference['value']}。来源：{reference['source']}"
            if reference.get("page"):
                note += f"，第 {reference['page']} 页"
            note += "。请核对后修改。"
            highlight = page.add_highlight_annot(matches[0])
            highlight.set_colors(stroke=(1.0, 0.78, 0.12))
            highlight.set_info(title="知识库参数核验", content=note)
            highlight.update()
            finding["annotation_applied"] = True
            applied += 1
        document.save(output_path, garbage=4, deflate=True)
        return applied
    finally:
        document.close()


def _json_safe_results(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {key: value for key, value in finding.items() if key != "segment"}
        for finding in findings
    ]


def run_review(
    job_id: str,
    application,
    owner_id: str,
    model_id: str,
    scope: str,
    selected_file_ids: list[str],
) -> None:
    job = get_review_job(job_id, owner_id)
    if job is None:
        return
    source_path = Path(job["source_path"])
    try:
        index = primary_file_index(application)
        if index is None:
            raise ValueError("当前没有可检索的知识库。")
        sources = list_accessible_sources(index, owner_id)
        accessible_ids = {source.id for source in sources}
        if scope == "select":
            if not selected_file_ids:
                raise ValueError("请在右侧勾选用于核验的知识库文档。")
            if any(file_id not in accessible_ids for file_id in selected_file_ids):
                raise ValueError("所选知识库文档不存在或无权访问。")
            search_ids = selected_file_ids
        else:
            search_ids = list(accessible_ids)
        if not search_ids:
            raise ValueError("当前没有可访问的知识库文档，请先在知识库页面上传权威资料。")

        is_image = source_path.suffix.lower() in IMAGE_REVIEW_FORMATS
        _set_review_job(job_id, status="识别图片文字" if is_image else "解析文档", progress=10)
        def report_ocr_progress(status: str, progress: int | None) -> None:
            _set_review_job(
                job_id,
                status=status,
                progress=progress if progress is not None else 14,
            )

        segments = job.get("segments") or extract_review_segments(
            source_path,
            progress_callback=report_ocr_progress if is_image else None,
        )
        if not segments:
            raise ValueError("文档中没有可读取的正文或表格。")
        report_identity = job["name"] + " " + " ".join(
            segment["text"][:400]
            for segment in segments[:3]
        )
        scoped_sources = [source for source in sources if source.id in search_ids]
        matching_sources = [
            source
            for source in scoped_sources
            if _product_name_matches(report_identity, source.name)
        ]
        updates: dict[str, Any] = {"segments": segments}
        if matching_sources:
            search_ids = [source.id for source in matching_sources]
            updates["knowledge_file_ids"] = search_ids
            updates["knowledge_files"] = [source.name for source in matching_sources]
        _set_review_job(job_id, **updates)

        settings = app_settings_for_user(application, owner_id)
        settings[f"index.options.{index.id}.num_retrieval"] = 5
        settings[f"index.options.{index.id}.use_reranking"] = False
        retrievers = index.get_retriever_pipelines(
            settings, owner_id, {"file_ids": search_ids}
        )
        if not retrievers:
            raise ValueError("当前知识库没有可用的检索器。")

        _set_review_job(job_id, status="提取报告参数", progress=25)
        parameters = _extract_report_parameters(model_id, segments)
        if not parameters:
            raise ValueError("没有提取到可核验的技术参数。")

        documents_by_parameter = {}
        retrieval_errors = {}
        for position, parameter in enumerate(parameters):
            _set_review_job(
                job_id,
                status=f"检索知识库 {position + 1}/{len(parameters)}",
                progress=30 + int(35 * position / max(len(parameters), 1)),
            )
            try:
                query = (
                    "设备型号 " + parameter["model_context"]
                    + " 参数 " + parameter["name"]
                    + " " + parameter["reported_value"]
                )
                documents_by_parameter[parameter["id"]] = retrievers[0](
                    text=query, top_k=5
                )
            except Exception as error:
                logger.exception("Knowledge-base retrieval failed for one report parameter")
                documents_by_parameter[parameter["id"]] = []
                retrieval_errors[parameter["id"]] = "知识库检索失败，请稍后重试或联系管理员。"

        reference_map = {}
        reference_errors = set()
        for offset in range(0, len(parameters), 5):
            batch = parameters[offset : offset + 5]
            _set_review_job(
                job_id,
                status=f"核对参数依据 {min(offset + 5, len(parameters))}/{len(parameters)}",
                progress=65 + int(15 * offset / max(len(parameters), 1)),
            )
            try:
                reference_map.update(
                    _resolve_authoritative_values(
                        model_id,
                        batch,
                        documents_by_parameter,
                    )
                )
            except Exception:
                logger.exception("Batch reference extraction failed")
                reference_errors.update(parameter["id"] for parameter in batch)

        findings = []
        for parameter in parameters:
            if parameter["id"] in retrieval_errors or parameter["id"] in reference_errors:
                error = retrieval_errors.get(parameter["id"], "知识库依据提取失败。")
                finding = {
                    "id": parameter["id"],
                    "name": parameter["name"],
                    "reported_value": parameter["reported_value"],
                    "model_context": parameter["model_context"],
                    "quote": parameter["quote"],
                    "status": "无法确认",
                    "reason": "检索或证据校验失败：" + error,
                    "location": {
                        key: value for key, value in parameter["segment"].items()
                        if key != "text"
                    },
                    "references": [],
                    "annotation_applied": False,
                    "segment": parameter["segment"],
                }
            else:
                finding = _parameter_result(
                    parameter,
                    reference_map.get(parameter["id"], []),
                )
            findings.append(finding)

        output_path = Path(job["directory"]) / f"核验批注{source_path.suffix.lower()}"
        annotation_count = 0
        if source_path.suffix.lower() in ANNOTATABLE_REVIEW_TYPES and any(
            finding["status"] == "不一致" for finding in findings
        ):
            _set_review_job(job_id, status="生成批注副本", progress=85)
            if source_path.suffix.lower() == ".pdf":
                annotation_count = annotate_pdf(source_path, output_path, findings)
            else:
                annotation_count = annotate_docx(source_path, output_path, findings)
            if not annotation_count:
                output_path.unlink(missing_ok=True)
        _set_review_job(job_id, status="生成摘要", progress=90)
        try:
            summary = _summary(model_id, segments)
        except Exception:
            logger.exception("Temporary review summary generation failed")
            summary = "报告摘要生成失败，参数核验结果仍可查看。"
        serialized = _json_safe_results(findings)
        counts = {
            status: sum(1 for item in serialized if item["status"] == status)
            for status in ("不一致", "匹配", "知识库依据冲突", "未找到依据", "无法确认")
        }
        _set_review_job(
            job_id,
            status="完成",
            progress=100,
            summary=summary,
            findings=serialized,
            counts=counts,
            annotation_count=annotation_count,
            annotated_available=output_path.is_file(),
        )
    except Exception as error:
        logger.exception("Temporary report review failed")
        detail = str(error)
        if not detail or not re.match(r"^[\u3400-\u9fff]", detail):
            detail = "临时核验处理失败，请联系管理员检查服务日志。"
        _set_review_job(
            job_id,
            status="失败",
            progress=100,
            error=detail[:600],
        )
        output_path = Path(job["directory"]) / f"核验批注{source_path.suffix.lower()}"
        output_path.unlink(missing_ok=True)
