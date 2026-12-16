"""Small durable SQLite job store for upload and review status."""

import json
import hashlib
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock
from uuid import uuid4

from theflow.settings import settings

_lock = Lock()
_database = Path(settings.KH_USER_DATA_DIR) / "api_tasks.db"
_initialized = False
_initialized_path = None


@contextmanager
def _connect():
    global _initialized, _initialized_path
    _database.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(_database, timeout=30)
    try:
        connection.row_factory = sqlite3.Row
        if not _initialized or _initialized_path != _database:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.executescript(
                """CREATE TABLE IF NOT EXISTS api_tasks (
                    id TEXT PRIMARY KEY, kind TEXT NOT NULL, owner_id TEXT NOT NULL,
                    state TEXT NOT NULL, payload TEXT NOT NULL, created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL, expires_at TEXT
                );
                CREATE INDEX IF NOT EXISTS ix_api_tasks_owner ON api_tasks(owner_id, kind);
                CREATE TABLE IF NOT EXISTS api_rate_limits (
                    bucket TEXT PRIMARY KEY, window_started REAL NOT NULL,
                    attempts INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS api_tool_audit (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    owner_id TEXT NOT NULL, conversation_id TEXT NOT NULL,
                    tool_name TEXT NOT NULL, argument_hash TEXT NOT NULL,
                    succeeded INTEGER NOT NULL, elapsed_ms INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                );"""
            )
            connection.commit()
            _initialized = True
            _initialized_path = _database
        connection.execute("PRAGMA busy_timeout=30000")
        with connection:
            yield connection
    finally:
        connection.close()


def create(kind: str, owner_id: str, payload: dict, expires_at=None) -> str:
    task_id = uuid4().hex
    now = datetime.now(timezone.utc).isoformat()
    with _lock, _connect() as connection:
        connection.execute(
            "INSERT INTO api_tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (task_id, kind, owner_id, "queued", json.dumps(payload, ensure_ascii=False),
             now, now, expires_at.isoformat() if expires_at else None),
        )
    return task_id


def get(task_id: str, owner_id: str, kind: str | None = None):
    with _lock, _connect() as connection:
        row = connection.execute(
            "SELECT id, kind, owner_id, state, payload, created_at, updated_at, expires_at "
            "FROM api_tasks WHERE id=? AND owner_id=? AND (? IS NULL OR kind=?)",
            (task_id, owner_id, kind, kind),
        ).fetchone()
    if row is None:
        return None
    return {**dict(row), "payload": json.loads(row["payload"])}


def get_by_id(task_id: str, kind: str | None = None):
    with _lock, _connect() as connection:
        row = connection.execute(
            "SELECT id, kind, owner_id, state, payload, created_at, updated_at, expires_at "
            "FROM api_tasks WHERE id=? AND (? IS NULL OR kind=?)",
            (task_id, kind, kind),
        ).fetchone()
    if row is None:
        return None
    return {**dict(row), "payload": json.loads(row["payload"])}


def list_for_owner(owner_id: str, kind: str, limit: int = 20):
    with _lock, _connect() as connection:
        rows = connection.execute(
            "SELECT id, state, payload, created_at, updated_at FROM api_tasks "
            "WHERE owner_id=? AND kind=? ORDER BY created_at DESC LIMIT ?",
            (owner_id, kind, max(1, min(limit, 100))),
        ).fetchall()
    return [
        {**dict(row), "payload": json.loads(row["payload"])}
        for row in rows
    ]


def consume_rate_limit(bucket: str, limit: int, window_seconds: int) -> bool:
    now = datetime.now(timezone.utc).timestamp()
    digest = hashlib.sha256(bucket.encode("utf-8")).hexdigest()
    with _lock, _connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT window_started, attempts FROM api_rate_limits WHERE bucket=?",
            (digest,),
        ).fetchone()
        if row is None or now - row["window_started"] >= window_seconds:
            connection.execute(
                "INSERT INTO api_rate_limits(bucket,window_started,attempts) VALUES(?,?,1) "
                "ON CONFLICT(bucket) DO UPDATE SET window_started=excluded.window_started, attempts=1",
                (digest, now),
            )
            return True
        if row["attempts"] >= limit:
            return False
        connection.execute(
            "UPDATE api_rate_limits SET attempts=attempts+1 WHERE bucket=?",
            (digest,),
        )
        return True


def update(task_id: str, owner_id: str, state: str, payload: dict):
    now = datetime.now(timezone.utc).isoformat()
    with _lock, _connect() as connection:
        cursor = connection.execute(
            "UPDATE api_tasks SET state=?, payload=?, updated_at=? WHERE id=? AND owner_id=?",
            (state, json.dumps(payload, ensure_ascii=False), now, task_id, owner_id),
        )
        if cursor.rowcount != 1:
            raise KeyError(f"任务不存在：{task_id}")


def list_expired(now: datetime | None = None):
    current = (now or datetime.now(timezone.utc)).isoformat()
    with _lock, _connect() as connection:
        rows = connection.execute(
            "SELECT id, owner_id, payload FROM api_tasks "
            "WHERE expires_at IS NOT NULL AND expires_at <= ? "
            "AND (state IN ('complete','failed','interrupted','完成','失败','服务中断') OR kind='review')",
            (current,),
        ).fetchall()
    return [
        {"id": task_id, "owner_id": owner_id, "payload": json.loads(payload)}
        for task_id, owner_id, payload in rows
    ]


def delete(task_id: str):
    with _lock, _connect() as connection:
        connection.execute("DELETE FROM api_tasks WHERE id=?", (task_id,))


def record_tool_call(owner_id, conversation_id, tool_name, argument_hash, succeeded, elapsed_ms):
    now = datetime.now(timezone.utc).isoformat()
    with _lock, _connect() as connection:
        connection.execute(
            "INSERT INTO api_tool_audit(owner_id,conversation_id,tool_name,argument_hash,succeeded,elapsed_ms,created_at) VALUES(?,?,?,?,?,?,?)",
            (owner_id, conversation_id, tool_name, argument_hash, int(succeeded), elapsed_ms, now),
        )


def recent_tool_calls(limit: int = 100):
    with _lock, _connect() as connection:
        rows = connection.execute(
            "SELECT id, owner_id, conversation_id, tool_name, argument_hash, succeeded, elapsed_ms, created_at FROM api_tool_audit ORDER BY id DESC LIMIT ?",
            (max(1, min(limit, 500)),),
        ).fetchall()
    return [dict(row) for row in rows]


def resume_interrupted_uploads():
    now = datetime.now(timezone.utc).isoformat()
    upload_root = (_database.parent / "api_upload_jobs").resolve()
    resumed = []
    with _lock, _connect() as connection:
        rows = connection.execute(
            "SELECT id, payload FROM api_tasks WHERE kind='upload' AND state='interrupted'"
        ).fetchall()
        for row in rows:
            payload = json.loads(row["payload"])
            paths = [Path(path).resolve() for path in payload.get("staged_paths", [])]
            if not paths or any(
                not path.is_file()
                or upload_root not in path.parents
                or path.parent.parent != upload_root
                for path in paths
            ):
                continue
            payload["status"] = "queued"
            payload.pop("error", None)
            payload.pop("interrupted_at_stage", None)
            payload["progress"] = 0
            payload["files"] = [
                {"name": path.name, "status": "indexing", "stage": "queued"}
                for path in paths
            ]
            connection.execute(
                "UPDATE api_tasks SET state='queued', payload=?, updated_at=? WHERE id=?",
                (json.dumps(payload, ensure_ascii=False), now, row["id"]),
            )
            resumed.append(row["id"])
    return resumed


def claim_next():
    now = datetime.now(timezone.utc).isoformat()
    with _lock, _connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT id, owner_id, kind, payload FROM api_tasks "
            "WHERE state='queued' ORDER BY created_at LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        connection.execute(
            "UPDATE api_tasks SET state='running', updated_at=? WHERE id=? AND state='queued'",
            (now, row["id"]),
        )
    return {
        "id": row["id"], "owner_id": row["owner_id"], "kind": row["kind"],
        "payload": json.loads(row["payload"]),
    }


def heartbeat(task_id: str, owner_id: str):
    now = datetime.now(timezone.utc).isoformat()
    with _lock, _connect() as connection:
        connection.execute(
            "UPDATE api_tasks SET updated_at=? WHERE id=? AND owner_id=? AND state='running'",
            (now, task_id, owner_id),
        )


def recover_stale_running(timeout_seconds: int = 900):
    cutoff = (datetime.now(timezone.utc) - timedelta(seconds=timeout_seconds)).isoformat()
    now = datetime.now(timezone.utc).isoformat()
    recovered = []
    with _lock, _connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        rows = connection.execute(
            "SELECT id, owner_id, kind, payload FROM api_tasks "
            "WHERE state='running' AND updated_at < ?",
            (cutoff,),
        ).fetchall()
        for row in rows:
            payload = json.loads(row["payload"])
            payload.update({"status": "interrupted", "error": "任务执行超时或工作进程已退出。"})
            connection.execute(
                "UPDATE api_tasks SET state='interrupted', payload=?, updated_at=? WHERE id=?",
                (json.dumps(payload, ensure_ascii=False), now, row["id"]),
            )
            recovered.append({
                "id": row["id"], "owner_id": row["owner_id"],
                "kind": row["kind"], "payload": payload,
            })
    return recovered


def recover_interrupted():
    now = datetime.now(timezone.utc).isoformat()
    with _lock, _connect() as connection:
        rows = connection.execute(
            "SELECT id, owner_id, payload FROM api_tasks WHERE state IN ('indexing','running')"
        ).fetchall()
        recovered = []
        for task_id, owner_id, raw in rows:
            payload = json.loads(raw)
            payload["error"] = "服务在任务完成前重启。可以查看已完成的阶段，并重新提交未完成文件。"
            if payload.get("status") and payload["status"] not in {"queued", "indexing"}:
                payload["interrupted_at_stage"] = payload.get("status")
            payload["status"] = "interrupted"
            connection.execute(
                "UPDATE api_tasks SET state='interrupted', payload=?, updated_at=? WHERE id=?",
                (json.dumps(payload, ensure_ascii=False), now, task_id),
            )
            recovered.append({"id": task_id, "owner_id": owner_id, "payload": payload})
    return recovered
