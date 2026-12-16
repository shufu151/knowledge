import logging
import shutil
import tempfile
import time
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path, PureWindowsPath
from zipfile import BadZipFile, ZipFile

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from PIL import Image, ImageOps, UnidentifiedImageError
from theflow.settings import settings as flowsettings

from ..dependencies import current_user
from ..services.document_review import (
    ANNOTATABLE_REVIEW_TYPES,
    IMAGE_REVIEW_FORMATS,
    MAX_DOCX_UNCOMPRESSED_BYTES,
    MAX_REVIEW_BYTES,
    REVIEW_TTL_SECONDS,
    cleanup_expired_reviews,
    get_review_job,
    review_jobs,
    review_jobs_lock,
    run_review,
)
from .. import task_store
from ..services.common import primary_file_index
from ktem.llms.manager import llms


router = APIRouter(prefix="/reviews", tags=["document-review"])
logger = logging.getLogger(__name__)


def _application():
    from ktem.api.app import get_application

    return get_application()


def _job_response(job: dict) -> dict:
    keys = (
        "id", "name", "status", "progress", "summary", "findings", "counts",
        "annotation_count", "annotated_available", "error", "knowledge_files",
    )
    response = {key: job[key] for key in keys if key in job}
    response["source_ready"] = bool(job.get("source_ready") or job.get("segments"))
    return response


@router.post("", status_code=202)
def create_review(
    upload: UploadFile = File(...),
    model: str | None = Form(default=None),
    scope: str = Form(default="all"),
    file_ids: list[str] = Form(default=[]),
    user=Depends(current_user),
):
    cleanup_expired_reviews()
    if scope not in {"all", "select"}:
        raise HTTPException(status_code=422, detail="检索范围无效。")
    if scope == "select" and not file_ids:
        raise HTTPException(status_code=422, detail="请在右侧勾选用于核验的知识库文档。")

    application = _application()
    if primary_file_index(application) is None:
        raise HTTPException(status_code=503, detail="当前没有可检索的知识库。")
    try:
        model_id = model or llms.get_default_name()
    except ValueError as error:
        raise HTTPException(status_code=503, detail="尚未配置可用的聊天模型。") from error
    if model_id not in llms.options():
        raise HTTPException(status_code=422, detail="所选聊天模型不可用。")

    filename = PureWindowsPath(upload.filename or "").name
    suffix = Path(filename).suffix.lower()
    if suffix not in ANNOTATABLE_REVIEW_TYPES and suffix not in IMAGE_REVIEW_FORMATS:
        raise HTTPException(status_code=415, detail="临时核验支持 PDF、DOCX、PNG、JPEG 和 WebP。")
    if not filename or any(char in filename for char in ':*?"<>|'):
        raise HTTPException(status_code=422, detail="文件名无效。")

    review_root = Path(flowsettings.KH_USER_DATA_DIR) / "api_review_jobs"
    review_root.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix="review-", dir=review_root))
    source_path = directory / ("source" + suffix)
    size = 0
    try:
        with source_path.open("xb") as output:
            while chunk := upload.file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_REVIEW_BYTES:
                    raise HTTPException(status_code=413, detail="核验文件不能超过 50 MB。")
                output.write(chunk)
        if suffix == ".pdf":
            if not source_path.read_bytes()[:5] == b"%PDF-":
                raise HTTPException(status_code=415, detail="上传文件不是有效的 PDF。")
        elif suffix == ".docx":
            try:
                with ZipFile(source_path) as archive:
                    if "word/document.xml" not in archive.namelist():
                        raise HTTPException(status_code=415, detail="上传文件不是有效的 DOCX。")
                    if sum(item.file_size for item in archive.infolist()) > MAX_DOCX_UNCOMPRESSED_BYTES:
                        raise HTTPException(status_code=413, detail="DOCX 解压内容超过允许大小。")
            except BadZipFile as error:
                raise HTTPException(status_code=415, detail="上传文件不是有效的 DOCX。") from error
        else:
            try:
                with Image.open(source_path) as image:
                    if image.format != IMAGE_REVIEW_FORMATS[suffix]:
                        raise HTTPException(status_code=415, detail="图片内容与扩展名不符。")
                    if getattr(image, "is_animated", False):
                        raise HTTPException(status_code=415, detail="请使用静态图片进行核验。")
                    image.verify()
            except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
                raise HTTPException(status_code=415, detail="图片损坏或尺寸超出解析限制。") from error

        created_at = time.time()
        job = {
            "id": None,
            "owner_id": user.id,
            "created_at": created_at,
            "directory": str(directory),
            "source_path": str(source_path),
            "name": filename,
            "status": "等待处理",
            "progress": 0,
            "review_model": model_id,
            "scope": scope,
            "file_ids": file_ids,
        }
        job_id = task_store.create(
            "review",
            user.id,
            job,
            expires_at=datetime.now(timezone.utc) + timedelta(seconds=REVIEW_TTL_SECONDS),
        )
        job["id"] = job_id
        with review_jobs_lock:
            review_jobs[job_id] = job
        return {"id": job_id, "status": "等待处理", "name": filename}
    except Exception:
        shutil.rmtree(directory, ignore_errors=True)
        raise
    finally:
        upload.file.close()


@router.get("/{job_id}")
def review_status(job_id: str, user=Depends(current_user)):
    job = get_review_job(job_id, user.id)
    if job is None:
        raise HTTPException(status_code=404, detail="找不到临时核验任务，或任务已过期。")
    return _job_response(job)


@router.post("/{job_id}/retry", status_code=202)
def retry_review(job_id: str, user=Depends(current_user)):
    job = get_review_job(job_id, user.id)
    task = task_store.get(job_id, user.id, "review")
    if job is None or task is None:
        raise HTTPException(status_code=404, detail="找不到临时核验任务，或任务已过期。")
    if task["state"] not in {"interrupted", "failed"}:
        raise HTTPException(status_code=409, detail="只有中断或失败的核验任务可以重新提交。")
    if not Path(job["source_path"]).is_file():
        raise HTTPException(status_code=410, detail="临时文件已过期，请重新上传。")
    payload = task["payload"]
    payload.update({"status": "等待处理", "progress": 0, "error": None})
    with review_jobs_lock:
        cached = review_jobs.get(job_id)
        if cached is not None:
            cached.update(payload)
            payload["segments"] = cached.get("segments", [])
    task_store.update(job_id, user.id, "queued", payload)
    return {"id": job_id, "status": "等待处理"}


@router.get("/{job_id}/thumbnail")
def review_thumbnail(job_id: str, user=Depends(current_user)):
    job = get_review_job(job_id, user.id)
    if job is None:
        raise HTTPException(status_code=404, detail="临时图片不存在或已过期。")
    source_path = Path(job["source_path"])
    if source_path.suffix.lower() not in IMAGE_REVIEW_FORMATS:
        raise HTTPException(status_code=404, detail="此文件没有图片缩略图。")

    try:
        with Image.open(source_path) as image:
            image.thumbnail((320, 320))
            preview = ImageOps.exif_transpose(image).convert("RGBA")
        with BytesIO() as output:
            preview.save(output, format="PNG")
            return Response(
                output.getvalue(),
                media_type="image/png",
                headers={"Cache-Control": "private, no-store"},
            )
    except (OSError, Image.DecompressionBombError) as error:
        raise HTTPException(status_code=404, detail="临时图片已失效或无法预览。") from error


@router.get("/{job_id}/original")
def review_original(job_id: str, user=Depends(current_user)):
    job = get_review_job(job_id, user.id)
    if job is None:
        raise HTTPException(status_code=404, detail="找不到临时核验任务，或任务已过期。")
    return FileResponse(
        job["source_path"],
        filename=job["name"],
        media_type="application/octet-stream",
    )


@router.get("/{job_id}/annotated")
def review_annotated(job_id: str, user=Depends(current_user)):
    job = get_review_job(job_id, user.id)
    if job is None:
        raise HTTPException(status_code=404, detail="找不到临时核验任务，或任务已过期。")
    if job.get("status") != "完成":
        raise HTTPException(status_code=409, detail="核验尚未完成。")
    output_path = Path(job["directory"]) / f"核验批注{Path(job['source_path']).suffix.lower()}"
    if not output_path.is_file():
        raise HTTPException(status_code=404, detail="带批注副本暂不可用。")
    return FileResponse(
        output_path,
        filename=f"{Path(job['name']).stem}_核验批注{Path(job['name']).suffix}",
        media_type="application/octet-stream",
    )
