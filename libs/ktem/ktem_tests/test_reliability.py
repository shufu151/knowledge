from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from uuid import uuid4
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from types import SimpleNamespace
from sqlalchemy import Column, JSON, create_engine
from sqlalchemy.pool import StaticPool
from sqlmodel import Field, Session, SQLModel

from ktem.api import task_store
from ktem.api.services.retrieval_evaluation import evaluate_case
from ktem.api.dependencies import current_user, require_admin
from ktem.api.routers import knowledge as knowledge_router
from ktem.api.routers import mcp as mcp_router
from ktem.api.schemas import MCPServerConfig
from ktem.reasoning.tool_audit import audit_tools
from ktem.index.file import access
from kotaemon.agents.tools import BaseTool
from ktem.security.model_secrets import (
    PREFIX,
    protect_mcp_config,
    protect_spec,
    public_mcp_config,
    public_spec,
    reveal_mcp_config,
    reveal_spec,
)


def test_task_store_survives_reopen_and_recovers_interrupted(tmp_path, monkeypatch):
    monkeypatch.setattr(task_store, "_database", tmp_path / "tasks.db")
    task_id = task_store.create("upload", "user-a", {"staged_paths": ["safe/path"]})
    assert task_store.get(task_id, "user-b", "upload") is None
    task_store.update(task_id, "user-a", "indexing", {"progress": 25})

    recovered = task_store.recover_interrupted()

    assert recovered == [{"id": task_id, "owner_id": "user-a", "payload": {
        "progress": 25,
        "error": "服务在任务完成前重启。可以查看已完成的阶段，并重新提交未完成文件。",
        "status": "interrupted",
    }}]
    assert task_store.get(task_id, "user-a")["state"] == "interrupted"


def test_task_claim_and_persisted_rate_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(task_store, "_database", tmp_path / "tasks.db")
    first = task_store.create("upload", "user-a", {"index_id": 1})
    second = task_store.create("upload", "user-b", {"index_id": 2})

    claimed = task_store.claim_next()
    assert claimed["id"] == first
    assert task_store.get(first, "user-a")["state"] == "running"
    assert task_store.claim_next()["id"] == second
    assert task_store.claim_next() is None

    assert task_store.consume_rate_limit("login:ip:user", 2, 900)
    assert task_store.consume_rate_limit("login:ip:user", 2, 900)
    assert not task_store.consume_rate_limit("login:ip:user", 2, 900)
    assert task_store.consume_rate_limit("login:other:user", 2, 900)


def test_interrupted_uploads_resume_only_from_application_staging(tmp_path, monkeypatch):
    data_root = tmp_path / "user_data"
    upload_root = data_root / "api_upload_jobs"
    batch_dir = upload_root / "batch-a"
    batch_dir.mkdir(parents=True)
    staged_file = batch_dir / "manual.pdf"
    staged_file.write_bytes(b"sample")
    outside_file = tmp_path / "outside.pdf"
    outside_file.write_bytes(b"sample")
    monkeypatch.setattr(task_store, "_database", data_root / "api_tasks.db")

    valid = task_store.create("upload", "user-a", {
        "staged_paths": [str(staged_file)],
        "files": [{"name": "manual.pdf", "stage": "embedding"}],
        "progress": 75,
    })
    invalid = task_store.create("upload", "user-a", {
        "staged_paths": [str(outside_file)],
    })
    task_store.update(valid, "user-a", "interrupted", {"staged_paths": [str(staged_file)]})
    task_store.update(invalid, "user-a", "interrupted", {"staged_paths": [str(outside_file)]})

    assert task_store.resume_interrupted_uploads() == [valid]
    resumed = task_store.get(valid, "user-a")
    assert resumed["state"] == "queued"
    assert resumed["payload"]["progress"] == 0
    assert resumed["payload"]["files"] == [
        {"name": "manual.pdf", "status": "indexing", "stage": "queued"}
    ]
    assert task_store.get(invalid, "user-a")["state"] == "interrupted"


def test_startup_recovery_leaves_queued_jobs_available(tmp_path, monkeypatch):
    monkeypatch.setattr(task_store, "_database", tmp_path / "tasks.db")
    queued_id = task_store.create("review", "user-a", {"status": "等待处理"})
    running_id = task_store.create("review", "user-a", {"status": "核验中"})
    task_store.update(running_id, "user-a", "running", {"status": "核验中"})

    recovered = task_store.recover_interrupted()

    assert [item["id"] for item in recovered] == [running_id]
    assert task_store.get(queued_id, "user-a")["state"] == "queued"
    assert task_store.get(running_id, "user-a")["state"] == "interrupted"


def test_retrieval_metrics_use_first_relevant_rank_and_deduplicated_sources():
    metrics = evaluate_case(["noise", "wanted", "wanted"], {"wanted"}, 2)

    assert metrics == {
        "recall_at_k": 1.0,
        "mrr": 0.5,
        "evidence_precision_at_k": 0.5,
        "retrieved_file_ids": ["noise", "wanted"],
    }


def test_mcp_admin_api_redacts_environment_values_and_checks_permissions(monkeypatch):
    class Manager:
        def __init__(self):
            self.servers = {}

        def info(self):
            return self.servers

        def get(self, name):
            return self.servers.get(name)

        def add(self, name, config):
            self.servers[name] = {"config": config}

        def update(self, name, config):
            self.servers[name] = {"config": config}

        def delete(self, name):
            self.servers.pop(name)

    manager = Manager()
    monkeypatch.setattr(mcp_router, "mcp_manager", manager)
    app = FastAPI()
    app.include_router(mcp_router.router)
    app.dependency_overrides[require_admin] = lambda: SimpleNamespace(username="admin")
    client = TestClient(app)

    response = client.post("/admin/mcp-servers", json={
        "name": "internal-tools",
        "transport": "stdio",
        "command": "python",
        "args": ["-m", "tool_server"],
        "env": {"SERVICE_TOKEN": "secret-do-not-return"},
    })
    assert response.status_code == 201
    assert response.json()["environment_variables"] == ["SERVICE_TOKEN"]
    assert "secret-do-not-return" not in response.text
    assert client.get("/admin/mcp-servers").json()[0]["name"] == "internal-tools"

    app.dependency_overrides.clear()
    app.dependency_overrides[current_user] = lambda: SimpleNamespace(admin=False)
    assert TestClient(app).get("/admin/mcp-servers").status_code == 403
    assert MCPServerConfig.model_validate({
        "name": "fetch",
        "transport": "sse",
        "url": "https://tools.example.test/sse",
    })


def test_agent_tool_audit_records_argument_hash_without_raw_text(tmp_path, monkeypatch):
    monkeypatch.setattr(task_store, "_database", tmp_path / "tasks.db")

    class EchoTool(BaseTool):
        name: str = "echo"
        description: str = "Returns the input"

        def _run_tool(self, tool_input):
            return tool_input

    wrapped = audit_tools([EchoTool()], "user-a", "conversation-a")[0]
    assert wrapped.run("sensitive input") == "sensitive input"

    audit = task_store.recent_tool_calls()
    assert len(audit) == 1
    assert audit[0]["owner_id"] == "user-a"
    assert audit[0]["conversation_id"] == "conversation-a"
    assert audit[0]["tool_name"] == "echo"
    assert audit[0]["succeeded"] == 1
    assert audit[0]["argument_hash"] != "sensitive input"


def test_model_secrets_encrypt_roundtrip_and_redact(monkeypatch):
    monkeypatch.setenv("KH_SECRET_ENCRYPTION_KEY", "test-encryption-secret")
    source = {"__type__": "provider.Model", "api_key": "provider-secret", "model": "unit-model"}
    protected = protect_spec(source)

    assert protected["api_key"].startswith(PREFIX)
    assert "provider-secret" not in protected["api_key"]
    assert reveal_spec(protected) == source
    assert public_spec(source)["api_key"] == ""
    assert protect_spec(protected) == protected


def test_mcp_environment_secrets_are_encrypted_and_redacted(monkeypatch):
    monkeypatch.setenv("KH_SECRET_ENCRYPTION_KEY", "test-encryption-secret")
    source = {
        "transport": "sse",
        "url": "https://internal.example.test/sse?token=secret-url",
        "env": {"SERVICE_TOKEN": "secret-env"},
        "enabled_tools": ["fetch"],
    }
    protected = protect_mcp_config(source)
    assert protected["env"]["SERVICE_TOKEN"].startswith(PREFIX)
    assert protected["url"].startswith(PREFIX)
    assert reveal_mcp_config(protected) == source
    public = public_mcp_config(protected)
    assert public["env"] == {"SERVICE_TOKEN": ""}
    assert public["url"] == ""


def test_source_permissions_filter_private_public_and_legacy_records(monkeypatch):
    table_name = f"test_sources_{uuid4().hex}"

    class Source(SQLModel, table=True):
        __tablename__ = table_name
        id: str = Field(primary_key=True)
        user: str
        name: str
        note: dict | None = Field(default=None, sa_column=Column(JSON))
        date_created: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    database = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Source.metadata.create_all(database)
    with Session(database) as session:
        session.add_all([
            Source(id="owner-private", user="user-a", name="private.txt", note={"visibility": "private"}),
            Source(id="shared-public", user="user-b", name="public.txt", note={"visibility": "public"}),
            Source(id="legacy-private", user="user-b", name="legacy.txt", note=None),
        ])
        session.commit()
    monkeypatch.setattr(access, "engine", database)
    index = SimpleNamespace(_resources={"Source": Source})

    assert {source.id for source in access.list_accessible_sources(index, "user-a")} == {
        "owner-private", "shared-public",
    }
    assert access.get_accessible_source(index, "legacy-private", "user-a") is None
    assert access.get_accessible_source(index, "legacy-private", "user-b").id == "legacy-private"


def test_knowledge_files_api_only_returns_accessible_sources(tmp_path, monkeypatch):
    table_name = f"test_api_sources_{uuid4().hex}"

    class ApiSource(SQLModel, table=True):
        __tablename__ = table_name
        id: str = Field(primary_key=True)
        user: str
        name: str
        size: int = 0
        path: str = "missing"
        note: dict | None = Field(default=None, sa_column=Column(JSON))
        date_created: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    database = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ApiSource.metadata.create_all(database)
    with Session(database) as session:
        session.add_all([
            ApiSource(id="own", user="user-a", name="own.pdf", note={"visibility": "private"}),
            ApiSource(id="shared", user="user-b", name="shared.pdf", note={"visibility": "public"}),
            ApiSource(id="hidden", user="user-b", name="hidden.pdf", note={"visibility": "private"}),
        ])
        session.commit()
    monkeypatch.setattr(access, "engine", database)
    monkeypatch.setattr(knowledge_router, "engine", database)
    monkeypatch.setattr(knowledge_router, "_application", lambda: object())
    monkeypatch.setattr(
        knowledge_router,
        "file_index",
        lambda application, index_id: SimpleNamespace(
            _resources={"Source": ApiSource, "FileStoragePath": tmp_path}
        ),
    )
    monkeypatch.setattr(knowledge_router, "_user_names", lambda user_ids: {})
    app = FastAPI()
    app.include_router(knowledge_router.router)
    app.dependency_overrides[current_user] = lambda: SimpleNamespace(id="user-a")

    response = TestClient(app).get("/indexes/1/files")

    assert response.status_code == 200
    assert {item["id"] for item in response.json()} == {"own", "shared"}


def test_upload_recovery_detects_missing_vector_records(monkeypatch):
    table_name = f"test_upload_index_{uuid4().hex}"

    class IndexRow(SQLModel, table=True):
        __tablename__ = table_name
        id: int | None = Field(default=None, primary_key=True)
        source_id: str
        target_id: str
        relation_type: str

    database = create_engine("sqlite://", connect_args={"check_same_thread": False})
    IndexRow.metadata.create_all(database)
    with Session(database) as session:
        session.add_all([
            IndexRow(source_id="complete", target_id="chunk-a", relation_type="document"),
            IndexRow(source_id="complete", target_id="chunk-a", relation_type="vector"),
            IndexRow(source_id="partial", target_id="chunk-b", relation_type="document"),
        ])
        session.commit()
    monkeypatch.setattr(knowledge_router, "engine", database)
    index = SimpleNamespace(_resources={"Index": IndexRow})

    assert knowledge_router._source_indexed_chunks(index, "complete") == (
        {"chunk-a"}, {"chunk-a"}
    )
    assert knowledge_router._source_indexed_chunks(index, "partial") == (
        {"chunk-b"}, set()
    )


def test_backup_restore_verifies_snapshot_and_preserves_legacy_mcp(tmp_path):
    pytest.importorskip("alembic")
    from scripts.knowledge_data import backup, restore, verify
    from scripts.migrate_database import migrate

    user_data = tmp_path / "user_data"
    user_data.mkdir()
    (tmp_path / "api-session.secret").write_text("unit-test-session-secret", encoding="utf-8")
    database_path = user_data / "sql.db"
    with closing(sqlite3.connect(database_path)) as database:
        database.execute("CREATE TABLE mcp_table (name TEXT PRIMARY KEY, command TEXT, args TEXT)")
        database.execute(
            "INSERT INTO mcp_table VALUES (?, ?, ?)",
            ("local-tools", "python", json.dumps(["-m", "tool_server"])),
        )
        database.commit()
    for component in ("files", "docstore", "vectorstore"):
        (user_data / component).mkdir()
        (user_data / component / "sample.txt").write_text(component, encoding="utf-8")

    snapshot = tmp_path / "snapshot"
    backup(user_data, snapshot)
    verify(snapshot)
    restored = tmp_path / "recovery" / "user_data"
    restore(snapshot, restored)
    assert (restored.parent / "api-session.secret").read_text(encoding="utf-8") == "unit-test-session-secret"
    assert migrate(restored / "sql.db").is_file()
    assert migrate(restored / "sql.db") is None

    with closing(sqlite3.connect(restored / "sql.db")) as database:
        command, config = database.execute(
            "SELECT command, config FROM mcp_table WHERE name='local-tools'"
        ).fetchone()
    assert command == "python"
    assert json.loads(config) == {"command": command, "args": ["-m", "tool_server"]}

    with pytest.raises(FileExistsError):
        restore(snapshot, restored)
    (snapshot / "payload" / "files" / "sample.txt").write_text("corrupted", encoding="utf-8")
    with pytest.raises(ValueError, match="校验"):
        verify(snapshot)

    malformed_db = tmp_path / "malformed.db"
    with closing(sqlite3.connect(malformed_db)) as database:
        database.execute("CREATE TABLE mcp_table (name TEXT PRIMARY KEY, command TEXT, args TEXT)")
        database.execute(
            "INSERT INTO mcp_table VALUES (?, ?, ?)",
            ("broken", "python", "{not-json"),
        )
        database.commit()
    with pytest.raises(ValueError):
        migrate(malformed_db)
    with closing(sqlite3.connect(malformed_db)) as database:
        columns = [column[1] for column in database.execute("PRAGMA table_info(mcp_table)")]
        assert columns == ["name", "command", "args"]
        assert database.execute(
            "SELECT version_num FROM alembic_version"
        ).fetchone() is None
    assert (tmp_path / "malformed.db.pre-migration").is_file()
    with pytest.raises(ValueError):
        migrate(malformed_db)
    assert list(tmp_path.glob("malformed.db.pre-migration-*"))
