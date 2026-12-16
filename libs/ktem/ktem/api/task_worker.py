import asyncio
import logging
import shutil
from datetime import datetime, timezone

from . import task_store

logger = logging.getLogger(__name__)


def _execute(task, application):
    task_id = task["id"]
    owner_id = task["owner_id"]
    payload = task["payload"]
    try:
        if task["kind"] == "upload":
            from .routers.knowledge import _run_upload_job

            _run_upload_job(
                task_id, payload["index_id"], owner_id,
                payload["visibility"], [],
            )
        elif task["kind"] == "review":
            from .services.document_review import run_review

            run_review(
                task_id, application, owner_id, payload["review_model"],
                payload["scope"], payload["file_ids"],
            )
        else:
            raise ValueError(f"未知任务类型：{task['kind']}")
    except Exception as error:
        logger.exception("Background task failed: %s", task_id)
        persisted = task_store.get_by_id(task_id)
        latest_payload = persisted["payload"] if persisted else payload
        latest_payload.update({"status": "failed", "error": str(error)})
        task_store.update(task_id, owner_id, "failed", latest_payload)


async def durable_worker(application):
    while True:
        task = task_store.claim_next()
        if task is None:
            for stale in task_store.recover_stale_running():
                if stale["kind"] == "upload":
                    task_store.update(
                        stale["id"], stale["owner_id"], "interrupted", stale["payload"]
                    )
                    task_store.resume_interrupted_uploads()
                elif stale["kind"] == "review":
                    from .services.document_review import (
                        REVIEW_TTL_SECONDS,
                        review_jobs,
                        review_jobs_lock,
                    )

                    payload = stale["payload"]
                    persisted = task_store.get_by_id(stale["id"])
                    created_at = datetime.fromisoformat(persisted["created_at"])
                    if (datetime.now(timezone.utc) - created_at).total_seconds() > REVIEW_TTL_SECONDS:
                        task_store.delete(stale["id"])
                        shutil.rmtree(payload.get("directory", ""), ignore_errors=True)
                        continue
                    with review_jobs_lock:
                        review_jobs[stale["id"]] = {
                            **payload, "id": stale["id"], "owner_id": stale["owner_id"],
                            "created_at": created_at.timestamp(),
                        }
                    task_store.update(stale["id"], stale["owner_id"], "interrupted", payload)
            await asyncio.sleep(0.4)
            continue
        heartbeat = asyncio.create_task(_heartbeat(task))
        await asyncio.to_thread(_execute, task, application)
        heartbeat.cancel()
        try:
            await heartbeat
        except asyncio.CancelledError:
            pass


async def _heartbeat(task):
    while True:
        await asyncio.sleep(10)
        await asyncio.to_thread(task_store.heartbeat, task["id"], task["owner_id"])
