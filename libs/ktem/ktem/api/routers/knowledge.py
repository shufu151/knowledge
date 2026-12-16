import logging
import tempfile
import shutil
import uuid
from pathlib import Path, PureWindowsPath
from hashlib import sha256

from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from decouple import config
from sqlalchemy import select
from sqlmodel import Session
from theflow.settings import settings as flowsettings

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
from .. import task_store

router = APIRouter(prefix="/indexes", tags=["knowledge"])
logger = logging.getLogger(__name__)


def _source_indexed_chunks(index, source_id: str) -> tuple[set[str], set[str]]:
    Index = index._resources["Index"]
    with Session(engine) as session:
        relations = session.execute(
            select(Index.target_id, Index.relation_type).where(
                Index.source_id == source_id,
                Index.relation_type.in_(("document", "vector")),
            )
        ).all()
    document_ids = {target_id for target_id, kind in relations if kind == "document"}
    vector_ids = {target_id for target_id, kind in relations if kind == "vector"}
    return document_ids, vector_ids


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
    task = task_store.get(job_id, owner_id, "upload")
    if task is None:
        logger.error("Upload task %s disappeared before execution", job_id)
        return
    job = task["payload"]
    paths = [Path(path) for path in job["staged_paths"]]
    visibility = job["visibility"]
    job["status"] = "indexing"
    task_store.update(job_id, owner_id, "running", job)
    try:
        application = _application()
        index = file_index(application, index_id)
        settings = app_settings_for_user(application, owner_id)
    except Exception as error:
        logger.exception("Could not initialize upload job %s", job_id)
        job.update({"status": "failed", "error": str(error)})
        task_store.update(job_id, owner_id, "failed", job)
        return
    completed = 0
    for path in paths:
        try:
            indexing = index.get_indexing_pipeline(settings, owner_id)
            worker = indexing.route(path)
            existing_id = worker.get_id_if_exists(path)
            if existing_id:
                with path.open("rb") as source_file:
                    staged_hash = sha256(source_file.read()).hexdigest()
                Source = index._resources["Source"]
                with Session(engine) as session:
                    existing = session.get(Source, existing_id)
                    same_upload = (
                        existing
                        and existing.path == staged_hash
                        and existing.user == owner_id
                    )
                    document_ids, vector_ids = _source_indexed_chunks(index, existing_id)
                    complete = same_upload and bool(document_ids) and document_ids == vector_ids
                    partial_path = existing.path if same_upload else None
                    if complete:
                        note = dict(existing.note or {})
                        note["visibility"] = visibility
                        existing.note = note
                        session.add(existing)
                        session.commit()
                        result = {
                            "name": path.name,
                            "id": existing_id,
                            "status": "complete",
                            "visibility": visibility,
                        }
                    elif same_upload:
                        result = None
                    else:
                        result = {
                            "name": path.name,
                            "status": "failed",
                            "error": "知识库中已存在同名文件。",
                        }
                if same_upload and not complete:
                    worker.delete_file(existing_id)
                    stored = (
                        index._resources["FileStoragePath"] / partial_path
                    ).resolve()
                    if stored.parent == index._resources["FileStoragePath"].resolve():
                        stored.unlink(missing_ok=True)
                    if document_ids:
                        vector_store = index._resources["VectorStore"]
                        try:
                            vector_store.delete(list(document_ids))
                        except Exception:
                            logger.warning(
                                "Could not remove incomplete vector records for %s",
                                existing_id,
                                exc_info=True,
                            )
                    existing_id = None
                if existing_id is None:
                    result = None
            else:
                result = None
            if result is None:
                events = indexing.stream(path, reindex=False)
                while True:
                    try:
                        next(events)
                        current = next(item for item in job["files"] if item["name"] == path.name)
                        current["stage"] = "indexing"
                        task_store.update(job_id, owner_id, "running", job)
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
        for position, item in enumerate(job["files"]):
            if item["name"] == path.name:
                job["files"][position] = result
                break
        job["progress"] = int(completed * 100 / len(paths))
        task_store.update(job_id, owner_id, "running", job)
    has_failures = any(item.get("status") == "failed" for item in job["files"])
    job["status"] = "failed" if has_failures else "complete"
    if has_failures:
        job["error"] = "部分文件索引失败，可重新处理失败任务。"
    task_store.update(job_id, owner_id, job["status"], job)
    if not has_failures:
        for path in paths:
            path.unlink(missing_ok=True)
        if paths:
            shutil.rmtree(paths[0].parent, ignore_errors=True)


@router.post("/{index_id}/files/batch", status_code=202)
def upload_files_batch(
    index_id: int,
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
    max_batch_files = config("KH_MAX_UPLOAD_FILES_PER_BATCH", default=50, cast=int)
    if len(uploads) > max_batch_files:
        raise HTTPException(413, f"单次最多上传 {max_batch_files} 个文件。")
    index = file_index(_application(), index_id)
    supported = _allowed_suffixes(index)
    max_size = int(index.config.get("max_file_size", 1000)) * 1024 * 1024
    batch_id = uuid.uuid4().hex
    staged_paths = []
    staged_dir = Path(flowsettings.KH_USER_DATA_DIR) / "api_upload_jobs" / batch_id
    staged_dirs = [staged_dir]
    filenames = [PureWindowsPath(upload.filename or "").name for upload in uploads]
    if len({name.casefold() for name in filenames}) != len(filenames):
        raise HTTPException(422, "同一批次不能包含重名文件。")
    try:
        staged_dir.mkdir(parents=True, exist_ok=False)
        for upload in uploads:
            filename = PureWindowsPath(upload.filename or "").name
            suffix = Path(filename).suffix.lower()
            if not suffix or suffix not in supported or any(char in filename for char in ':*?"<>|'):
                raise HTTPException(415, f"不支持文件类型：{filename}")
            target = staged_dir / filename
            size = 0
            with target.open("xb") as output:
                while chunk := upload.file.read(1024 * 1024):
                    size += len(chunk)
                    if max_size and size > max_size:
                        raise HTTPException(413, f"文件超过知识库大小限制：{filename}")
                    output.write(chunk)
            staged_paths.append(target)
        batch_id = task_store.create("upload", user.id, {
                "index_id": index_id,
                "status": "queued",
                "progress": 0,
                "visibility": visibility,
                "staged_paths": [str(path.resolve()) for path in staged_paths],
                "files": [{"name": path.name, "status": "indexing", "stage": "queued"} for path in staged_paths],
            })
    except Exception:
        for folder in staged_dirs:
            shutil.rmtree(folder, ignore_errors=True)
        raise
    finally:
        for upload in uploads:
            upload.file.close()
    return {"id": batch_id, "status": "indexing", "count": len(staged_paths)}


@router.get("/{index_id}/jobs/{job_id}")
def upload_job_status(index_id: int, job_id: str, user=Depends(current_user)):
    job = task_store.get(job_id, user.id, "upload")
    if job is None or job["payload"].get("index_id") != index_id:
        raise HTTPException(404, "找不到上传任务。")
    payload = dict(job["payload"])
    payload.pop("staged_paths", None)
    payload["state"] = job["state"]
    return payload


@router.get("/{index_id}/jobs")
def list_upload_jobs(index_id: int, user=Depends(current_user)):
    jobs = task_store.list_for_owner(user.id, "upload")
    return [
        {
            "id": task["id"],
            "state": task["state"],
            **{key: value for key, value in task["payload"].items()
               if key not in {"staged_paths", "index_id", "visibility"}},
        }
        for task in jobs
        if task["payload"].get("index_id") == index_id
    ]


@router.post("/{index_id}/jobs/{job_id}/retry", status_code=202)
def retry_upload_job(index_id: int, job_id: str, user=Depends(current_user)):
    task = task_store.get(job_id, user.id, "upload")
    if task is None or task["payload"].get("index_id") != index_id:
        raise HTTPException(404, "找不到上传任务。")
    payload = task["payload"]
    if task["state"] not in {"interrupted", "failed"}:
        raise HTTPException(409, "只有中断或失败的任务可以重新提交。")
    upload_root = (Path(flowsettings.KH_USER_DATA_DIR) / "api_upload_jobs").resolve()
    paths = [Path(path).resolve() for path in payload.get("staged_paths", [])]
    if not paths or any(
        not path.is_file()
        or upload_root not in path.parents
        or path.parent.parent != upload_root
        for path in paths
    ):
        raise HTTPException(410, "临时上传文件已不存在，请重新上传。")
    payload["progress"] = 0
    payload["status"] = "queued"
    payload["files"] = [{"name": path.name, "status": "indexing", "stage": "queued"} for path in paths]
    payload.pop("error", None)
    payload.pop("interrupted_at_stage", None)
    task_store.update(job_id, user.id, "queued", payload)
    return {"id": job_id, "status": "queued"}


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
