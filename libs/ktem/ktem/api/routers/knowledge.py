import logging
import tempfile
import threading
import uuid
from pathlib import Path, PureWindowsPath

from fastapi import APIRouter, BackgroundTasks, Depends, File, Header, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlmodel import Session

from ktem.db.engine import engine
from ktem.db.models import User
from ktem.index.file.access import (
    get_accessible_source,
    list_accessible_sources,
    source_visibility,
)

from ..dependencies import current_user
from ..schemas import VisibilityUpdate
from ..services.common import app_settings_for_user, file_index, primary_file_index
from ..schemas import FileRename

router = APIRouter(prefix="/indexes", tags=["knowledge"])
logger = logging.getLogger(__name__)
_upload_jobs: dict[str, dict] = {}
_upload_jobs_lock = threading.Lock()


def _application():
    from ktem.api.app import get_application

    return get_application()


def _user_names(user_ids: set[str]) -> dict[str, str]:
    if not user_ids:
        return {}
    with Session(engine) as session:
        users = session.execute(select(User).where(User.id.in_(user_ids))).scalars().all()
    return {user.id: user.username for user in users}


def _allowed_suffixes(index) -> list[str]:
    configured = index.config.get("supported_file_types", "")
    return list(dict.fromkeys(item.strip().lower() for item in configured.split(",") if item.strip()))


@router.get("")
def list_indexes(user=Depends(current_user)):
    index = primary_file_index(_application())
    if index is None:
        return []
    return [{
        "id": index.id,
        "name": index.name,
        "supported_file_types": _allowed_suffixes(index),
    }]


@router.get("/{index_id}/files")
def list_files(index_id: int, user=Depends(current_user)):
    index = file_index(_application(), index_id)
    sources = list_accessible_sources(index, user.id)
    owner_names = _user_names({source.user for source in sources})
    return [
        {
            "id": source.id,
            "name": source.name,
            "size": source.size,
            "created_at": source.date_created.isoformat(),
            "visibility": source_visibility(source),
            "owner": owner_names.get(source.user, ""),
            "owned_by_me": source.user == user.id,
            "file_available": bool(
                source.path
                and (index._resources["FileStoragePath"] / source.path).is_file()
            ),
        }
        for source in sources
    ]


def _run_upload_job(job_id: str, index_id: int, owner_id: str, visibility: str, paths: list[Path]):
    application = _application()
    index = file_index(application, index_id)
    settings = app_settings_for_user(application, owner_id)
    completed = 0
    for path in paths:
        try:
            indexing = index.get_indexing_pipeline(settings, owner_id)
            worker = indexing.route(path)
            if worker.get_id_if_exists(path):
                result = {"name": path.name, "status": "failed", "error": "知识库中已存在同名文件。"}
            else:
                events = indexing.stream(path, reindex=False)
                while True:
                    try:
                        next(events)
                        with _upload_jobs_lock:
                            job = _upload_jobs[job_id]
                            current = next(item for item in job["files"] if item["name"] == path.name)
                            current["stage"] = "indexing"
                    except StopIteration as finished:
                        file_ids, errors, _ = finished.value
                        file_id = next((item for item in file_ids if item), None)
                        error = next((item for item in errors if item), None)
                        if not file_id:
                            Source = index._resources["Source"]
                            with Session(engine) as session:
                                partial = session.scalars(
                                    select(Source).where(
                                        Source.name == path.name,
                                        Source.user == owner_id,
                                    )
                                ).first()
                                partial_id = partial.id if partial else None
                                partial_path = partial.path if partial else None
                            if partial_id:
                                worker.delete_file(partial_id)
                                if partial_path:
                                    stored = (index._resources["FileStoragePath"] / partial_path).resolve()
                                    if stored.parent == index._resources["FileStoragePath"].resolve():
                                        stored.unlink(missing_ok=True)
                            result = {"name": path.name, "status": "failed", "error": error or "文件解析或建立索引失败。"}
                        else:
                            Source = index._resources["Source"]
                            with Session(engine) as session:
                                source = session.get(Source, file_id)
                                note = dict(source.note or {})
                                note["visibility"] = visibility
                                source.note = note
                                session.add(source)
                                session.commit()
                            result = {"name": path.name, "id": file_id, "status": "complete", "visibility": visibility}
                        break
        except Exception as error:
            logger.exception("Failed to index uploaded file %s", path.name)
            result = {"name": path.name, "status": "failed", "error": str(error)}
        completed += 1
        with _upload_jobs_lock:
            job = _upload_jobs[job_id]
            for position, item in enumerate(job["files"]):
                if item["name"] == path.name:
                    job["files"][position] = result
                    break
            job["progress"] = int(completed * 100 / len(paths))
    with _upload_jobs_lock:
        _upload_jobs[job_id]["status"] = "complete"
    for path in paths:
        path.unlink(missing_ok=True)
        path.parent.rmdir()


@router.post("/{index_id}/files/batch", status_code=202)
def upload_files_batch(
    index_id: int,
    background_tasks: BackgroundTasks,
    uploads: list[UploadFile] = File(...),
    visibility: str = Query(default="private", pattern="^(private|public)$"),
    upload_intent: str | None = Header(default=None, alias="X-Upload-Intent"),
    user=Depends(current_user),
):
    # Older chat pages call the same batch endpoint as the knowledge library.
    if upload_intent != "knowledge-library":
        raise HTTPException(409, "请刷新页面。新增知识库文档请使用知识库页面的上传入口。")
    if not uploads:
        raise HTTPException(422, "请选择要上传的文件。")
    if len(uploads) > 50:
        raise HTTPException(413, "单次最多上传 50 个文件。")
    index = file_index(_application(), index_id)
    supported = _allowed_suffixes(index)
    max_size = int(index.config.get("max_file_size", 1000)) * 1024 * 1024
    batch_id = uuid.uuid4().hex
    staged_paths = []
    staged_dirs = []
    filenames = [PureWindowsPath(upload.filename or "").name for upload in uploads]
    if len({name.casefold() for name in filenames}) != len(filenames):
        raise HTTPException(422, "同一批次不能包含重名文件。")
    try:
        for upload in uploads:
            filename = PureWindowsPath(upload.filename or "").name
            suffix = Path(filename).suffix.lower()
            if not suffix or suffix not in supported or any(char in filename for char in ':*?"<>|'):
                raise HTTPException(415, f"不支持文件类型：{filename}")
            folder = tempfile.TemporaryDirectory()
            staged_dirs.append(folder)
            target = Path(folder.name) / filename
            size = 0
            with target.open("xb") as output:
                while chunk := upload.file.read(1024 * 1024):
                    size += len(chunk)
                    if max_size and size > max_size:
                        raise HTTPException(413, f"文件超过知识库大小限制：{filename}")
                    output.write(chunk)
            staged_paths.append(target)
        with _upload_jobs_lock:
            _upload_jobs[batch_id] = {
                "id": batch_id,
                "index_id": index_id,
                "status": "indexing",
                "progress": 0,
                "files": [{"name": path.name, "status": "indexing", "stage": "queued"} for path in staged_paths],
                "owner_id": user.id,
                "staged_dirs": staged_dirs,
            }
        background_tasks.add_task(_run_upload_job, batch_id, index_id, user.id, visibility, staged_paths)
    except Exception:
        for folder in staged_dirs:
            folder.cleanup()
        raise
    finally:
        for upload in uploads:
            upload.file.close()
    return {"id": batch_id, "status": "indexing", "count": len(staged_paths)}


@router.get("/{index_id}/jobs/{job_id}")
def upload_job_status(index_id: int, job_id: str, user=Depends(current_user)):
    with _upload_jobs_lock:
        job = _upload_jobs.get(job_id)
        if job is None or job["owner_id"] != user.id or job["index_id"] != index_id:
            raise HTTPException(404, "找不到上传任务。")
        return {key: value for key, value in job.items() if key not in {"owner_id", "staged_dirs"}}


@router.post("/{index_id}/files", status_code=201)
def upload_file(
    index_id: int,
    upload: UploadFile = File(...),
    visibility: str = Query(default="private", pattern="^(private|public)$"),
    user=Depends(current_user),
):
    if visibility not in {"private", "public"}:
        raise HTTPException(status_code=422, detail="可见范围只能是 private 或 public。")
    application = _application()
    index = file_index(application, index_id)
    filename = PureWindowsPath(upload.filename or "").name
    suffix = Path(filename).suffix.lower()
    allowed_suffixes = _allowed_suffixes(index)
    if not suffix or suffix not in allowed_suffixes or any(char in filename for char in ':*?"<>|'):
        raise HTTPException(status_code=415, detail="不支持该文件类型。")

    max_size = int(index.config.get("max_file_size", 1000)) * 1024 * 1024
    total_size = 0
    temporary = tempfile.TemporaryDirectory()
    try:
        temp_path = Path(temporary.name) / filename
        with temp_path.open("xb") as temp_file:
            while chunk := upload.file.read(1024 * 1024):
                total_size += len(chunk)
                if max_size and total_size > max_size:
                    raise HTTPException(status_code=413, detail="文件超过知识库大小限制。")
                temp_file.write(chunk)

        settings = app_settings_for_user(application, user.id)
        indexing = index.get_indexing_pipeline(settings, user.id)
        worker = indexing.route(temp_path)
        if worker.get_id_if_exists(temp_path):
            raise HTTPException(status_code=409, detail="知识库中已存在同名文件。")
        events = indexing.stream(temp_path, reindex=False)
        try:
            while True:
                next(events)
        except StopIteration as finished:
            result_ids, result_errors, _ = finished.value
        file_id = next((item for item in result_ids if item), None)
        errors = [item for item in result_errors if item]
        if not file_id:
            Source = index._resources["Source"]
            with Session(engine) as session:
                partial = session.exec(
                    select(Source).where(Source.name == filename, Source.user == user.id)
                ).first()
                partial_id = partial.id if partial else None
                partial_path = partial.path if partial else None
            if partial_id:
                worker.delete_file(partial_id)
                if partial_path:
                    stored_file = (index._resources["FileStoragePath"] / partial_path).resolve()
                    if stored_file.parent == index._resources["FileStoragePath"].resolve():
                        stored_file.unlink(missing_ok=True)
            logger.warning("Indexing failed: %s", errors)
            raise HTTPException(status_code=422, detail="文件解析或建立索引失败，请检查文件和服务端日志。")

        Source = index._resources["Source"]
        with Session(engine) as session:
            source = session.get(Source, file_id)
            if source is None or source.user != user.id:
                raise HTTPException(status_code=500, detail="无法确认文件所有权。")
            note = dict(source.note or {})
            note["visibility"] = visibility
            source.note = note
            session.add(source)
            session.commit()
        return {"id": file_id, "name": filename, "size": total_size, "visibility": visibility, "status": "indexed"}
    finally:
        upload.file.close()
        temporary.cleanup()


@router.get("/{index_id}/files/{file_id}/download")
def download_file(index_id: int, file_id: str, user=Depends(current_user)):
    index = file_index(_application(), index_id)
    source = get_accessible_source(index, file_id, user.id)
    if source is None:
        raise HTTPException(status_code=404, detail="找不到此文件。")
    root = index._resources["FileStoragePath"].resolve()
    path = (root / source.path).resolve()
    if path.parent != root or not path.is_file():
        raise HTTPException(status_code=404, detail="文件索引仍存在，但原始文件副本已丢失。请重新上传原文件以恢复下载和共享。")
    return FileResponse(path, filename=source.name, media_type="application/octet-stream")


@router.patch("/{index_id}/files/{file_id}/name")
def rename_file(index_id: int, file_id: str, payload: FileRename, user=Depends(current_user)):
    index = file_index(_application(), index_id)
    Source = index._resources["Source"]
    filename = PureWindowsPath(payload.name.strip()).name
    if not filename or filename != payload.name.strip() or any(char in filename for char in ':*?"<>|'):
        raise HTTPException(422, "文件名无效。")
    if Path(filename).suffix.lower() != Path(payload.name).suffix.lower():
        raise HTTPException(422, "重命名时请保留原文件扩展名。")
    with Session(engine) as session:
        source = session.get(Source, file_id)
        if source is None or (source.user != user.id and source_visibility(source) != "public"):
            raise HTTPException(404, "找不到此文件。")
        if source.user != user.id:
            raise HTTPException(403, "只有文件所有者可以重命名。")
        duplicate = session.exec(
            select(Source.id).where(Source.name == filename, Source.user == user.id, Source.id != file_id)
        ).first()
        if duplicate:
            raise HTTPException(409, "你已经上传了同名文件。")
        index_table = index._resources["Index"]
        document_ids = session.execute(
            select(index_table.target_id).where(
                index_table.source_id == file_id,
                index_table.relation_type == "document",
            )
        ).scalars().all()
        source.name = filename
        session.add(source)
        session.commit()
    if document_ids:
        chunks = index._resources["DocStore"].get(document_ids)
        for chunk in chunks:
            chunk.metadata["file_name"] = filename
        index._resources["DocStore"].add(chunks, ids=document_ids)
    return {"id": file_id, "name": filename}


@router.patch("/{index_id}/files/{file_id}/visibility")
def set_file_visibility(index_id: int, file_id: str, payload: VisibilityUpdate, user=Depends(current_user)):
    index = file_index(_application(), index_id)
    Source = index._resources["Source"]
    with Session(engine) as session:
        source = session.get(Source, file_id)
        if source is None or (source.user != user.id and source_visibility(source) != "public"):
            raise HTTPException(status_code=404, detail="找不到此文件。")
        if source.user != user.id:
            raise HTTPException(status_code=403, detail="只有文件所有者可以更改共享范围。")
        note = dict(source.note or {})
        note["visibility"] = payload.visibility
        source.note = note
        session.add(source)
        session.commit()
    return {"id": file_id, "visibility": payload.visibility}


@router.delete("/{index_id}/files/{file_id}", status_code=204)
def delete_file(index_id: int, file_id: str, user=Depends(current_user)):
    application = _application()
    index = file_index(application, index_id)
    source = get_accessible_source(index, file_id, user.id)
    if source is None:
        raise HTTPException(status_code=404, detail="找不到此文件。")
    if source.user != user.id:
        raise HTTPException(status_code=403, detail="只有文件所有者可以删除此文件。")
    pipeline = index.get_indexing_pipeline(app_settings_for_user(application, user.id), user.id)
    pipeline.route(Path(source.name)).delete_file(file_id)
    stored_file = (index._resources["FileStoragePath"] / source.path).resolve()
    if stored_file.parent == index._resources["FileStoragePath"].resolve():
        stored_file.unlink(missing_ok=True)
