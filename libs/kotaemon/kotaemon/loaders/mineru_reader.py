import io
import time
import uuid
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Callable, Optional

import requests
from decouple import config
from llama_index.core.readers.base import BaseReader

from kotaemon.base import Document


class MinerUReader(BaseReader):
    """Upload a local document to MinerU and return its Markdown extraction."""

    def load_data(
        self,
        file: Path,
        extra_info: Optional[dict] = None,
        progress_callback: Optional[Callable[[str, Optional[int]], None]] = None,
        **kwargs,
    ) -> list[Document]:
        file = Path(file)
        if file.suffix.lower() in {".tif", ".tiff"}:
            from PIL import Image, ImageSequence

            documents = []
            with Image.open(file) as image, TemporaryDirectory() as directory:
                for page, frame in enumerate(ImageSequence.Iterator(image), start=1):
                    converted = Path(directory) / f"{file.stem}-{page}.png"
                    frame.convert("RGB").save(converted)
                    metadata = {**(extra_info or {}), "page_label": page}
                    for document in self.load_data(
                        converted,
                        extra_info=metadata,
                        progress_callback=progress_callback,
                    ):
                        document.metadata["file_name"] = file.name
                        documents.append(document)
            return documents

        token = config("MINERU_TOKEN", default="")
        if not token:
            raise ValueError("请先在 .env 中配置 MINERU_TOKEN")

        base_url = config("MINERU_BASE_URL", default="https://mineru.net").rstrip("/")
        model_version = config("MINERU_MODEL_VERSION", default="vlm")
        language = config("MINERU_LANGUAGE", default="ch")
        timeout = config("MINERU_TIMEOUT", default=600, cast=int)
        headers = {"Authorization": f"Bearer {token}"}
        api_base = f"{base_url}/api/v4"

        def report_progress(stage: str, progress: Optional[int] = None) -> None:
            if progress_callback:
                progress_callback(stage, progress)

        report_progress("正在申请 MinerU 上传地址", 10)

        response = requests.post(
            f"{api_base}/file-urls/batch",
            headers={**headers, "Content-Type": "application/json"},
            json={
                "files": [
                    {
                        "name": Path(file).name,
                        "data_id": uuid.uuid4().hex,
                        "is_ocr": True,
                    }
                ],
                "model_version": model_version,
                "language": language,
            },
            timeout=30,
        )
        response.raise_for_status()
        result = response.json()
        if result.get("code") != 0:
            raise RuntimeError(f"MinerU 申请上传链接失败：{result.get('msg', result)}")

        data = result.get("data", {})
        batch_id = data.get("batch_id")
        file_urls = data.get("file_urls", [])
        if not batch_id or not file_urls:
            raise RuntimeError("MinerU 没有返回批次编号或上传链接")

        with Path(file).open("rb") as stream:
            report_progress("正在上传图片到 MinerU", 12)
            upload_response = requests.put(file_urls[0], data=stream, timeout=120)
        upload_response.raise_for_status()
        report_progress("图片已上传，等待 MinerU 云端识别", 14)

        deadline = time.monotonic() + timeout
        markdown_url = None
        error_message = ""
        while time.monotonic() < deadline:
            status_response = requests.get(
                f"{api_base}/extract-results/batch/{batch_id}",
                headers=headers,
                timeout=30,
            )
            status_response.raise_for_status()
            status_result = status_response.json()
            if status_result.get("code") != 0:
                raise RuntimeError(
                    f"MinerU 查询任务失败：{status_result.get('msg', status_result)}"
                )

            results = status_result.get("data", {}).get("extract_result", [])
            if isinstance(results, dict):
                results = [results]
            file_result = next(
                (item for item in results if item.get("file_name") == Path(file).name),
                results[0] if results else {},
            )
            state = file_result.get("state")
            if state == "done":
                report_progress("MinerU 文字识别完成，正在读取结果", 24)
                markdown_url = file_result.get("full_zip_url")
                break
            if state == "failed":
                error_message = file_result.get("err_msg", "未知错误")
                raise RuntimeError(f"MinerU 解析失败：{error_message}")
            extraction = file_result.get("extract_progress") or {}
            extracted_pages = extraction.get("extracted_pages")
            total_pages = extraction.get("total_pages")
            if isinstance(extracted_pages, int) and isinstance(total_pages, int) and total_pages > 0:
                percent = 14 + int(9 * min(extracted_pages, total_pages) / total_pages)
                report_progress(
                    f"MinerU 正在识别图片文字（{extracted_pages}/{total_pages} 页）",
                    percent,
                )
            else:
                state_label = {
                    "pending": "云端排队中",
                    "running": "正在识别图片文字",
                    "converting": "正在整理识别结果",
                }.get(state, "正在处理图片")
                report_progress(f"MinerU {state_label}", 14)
            time.sleep(3)

        if not markdown_url:
            raise TimeoutError(f"MinerU 解析超过 {timeout} 秒仍未完成")

        archive_response = requests.get(markdown_url, timeout=120)
        archive_response.raise_for_status()
        with zipfile.ZipFile(io.BytesIO(archive_response.content)) as archive:
            markdown_name = next(
                (
                    name
                    for name in archive.namelist()
                    if Path(name).name.lower() == "full.md"
                ),
                None,
            )
            if not markdown_name:
                raise RuntimeError("MinerU 结果压缩包中没有 full.md")
            markdown = archive.read(markdown_name).decode("utf-8-sig").strip()

        if not markdown:
            raise ValueError("MinerU 没有从文件中提取到可索引内容")

        metadata = dict(extra_info or {})
        metadata["file_name"] = Path(file).name
        metadata["loader"] = "MinerUReader"
        return [Document(text=markdown, metadata=metadata)]

    def run(self, file: Path, extra_info: Optional[dict] = None, **kwargs):
        return self.load_data(file, extra_info=extra_info, **kwargs)
