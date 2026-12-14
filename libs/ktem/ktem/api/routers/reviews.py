import logging
import shutil
import tempfile
import time
import uuid
from pathlib import Path, PureWindowsPath
from zipfile import BadZipFile, ZipFile

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from PIL import Image, UnidentifiedImageError

from ..dependencies import current_user
from ..services.document_review import (
    ANNOTATABLE_REVIEW_TYPES,
    IMAGE_REVIEW_FORMATS,
    MAX_DOCX_UNCOMPRESSED_BYTES,
    MAX_REVIEW_BYTES,
    cleanup_expired_reviews,
    get_review_job,
    review_jobs,
    review_jobs_lock,
    run_review,
)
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
        "annotation_count", "annotated_available", "error",
    )
    return {key: job[key] for key in keys if key in job}


@router.post("", status_code=202)
def create_review(
    background_tasks: BackgroundTasks,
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

    directory = Path(tempfile.mkdtemp(prefix="ktem-review-"))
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

        job_id = uuid.uuid4().hex
        with review_jobs_lock:
            review_jobs[job_id] = {
                "id": job_id,
                "owner_id": user.id,
                "directory": str(directory),
                "source_path": str(source_path),
                "name": filename,
                "status": "等待处理",
                "progress": 0,
                "created_at": time.time(),
            }
        background_tasks.add_task(
            run_review, job_id, application, user.id, model_id, scope, file_ids
        )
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
