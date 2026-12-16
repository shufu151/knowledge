"""Offline snapshots of a local SQLite-backed knowledge library."""

import argparse
import hashlib
import json
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from stat import FILE_ATTRIBUTE_REPARSE_POINT
from tempfile import TemporaryDirectory


DATABASES = ("sql.db", "api_tasks.db")
SECRET_FILES = ("api-session.secret",)
DIRECTORIES = (
    "files", "docstore", "vectorstore", "api_upload_jobs", "api_review_jobs"
)
COMPONENTS = DATABASES + SECRET_FILES + DIRECTORIES


def check_path(path):
    attributes = getattr(path.lstat(), "st_file_attributes", 0)
    if path.is_symlink() or attributes & FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"快照不支持链接或重解析点：{path}")


def inventory(root):
    check_path(root)
    entries = {}
    for path in sorted(root.iterdir()):
        check_path(path)
        if path.is_dir():
            entries[path.name + "/"] = None
            for name, digest in inventory(path).items():
                entries[f"{path.name}/{name}"] = digest
        elif path.is_file():
            digest = hashlib.sha256()
            with path.open("rb") as reader:
                for chunk in iter(lambda: reader.read(1024 * 1024), b""):
                    digest.update(chunk)
            entries[path.name] = digest.hexdigest()
        else:
            raise ValueError(f"不支持特殊文件：{path}")
    return entries


def verify(snapshot):
    check_path(snapshot)
    manifest = snapshot / "manifest.json"
    check_path(manifest)
    payload = snapshot / "payload"
    entries = inventory(payload)
    if (not set(COMPONENTS).issubset({item.name for item in payload.iterdir()})
            or json.loads(manifest.read_text(encoding="utf-8")) != {"version": 1, "entries": entries}):
        raise ValueError("快照组件或校验值不匹配。")
    for name in DATABASES:
        uri = (payload / name).resolve().as_uri() + "?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True)) as database:
            if database.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise ValueError(f"SQLite 完整性检查失败：{name}")
    return entries


def publish(staged, destination):
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"目标已存在：{destination}")
    staged.rename(destination)


def backup(user_data, destination, overrides=None):
    sources = {name: user_data / name for name in COMPONENTS}
    sources["api-session.secret"] = user_data.parent / "api-session.secret"
    sources.update(overrides or {})
    for name, source in sources.items():
        if name in {
            "api_tasks.db", "api_upload_jobs", "api_review_jobs", "uploads"
        } and not source.exists():
            continue
        check_path(source)
        resolved = source.resolve()
        if resolved == destination.resolve() or resolved in destination.resolve().parents:
            raise ValueError("快照不能写入源数据组件内。")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".kh-backup-", dir=destination.parent) as directory:
        staged = Path(directory) / "snapshot"
        payload = staged / "payload"
        payload.mkdir(parents=True)
        for name in DATABASES:
            target = payload / name
            source = sources[name]
            if not source.exists():
                with closing(sqlite3.connect(target)):
                    pass
                continue
            uri = source.resolve().as_uri() + "?mode=ro"
            with closing(sqlite3.connect(uri, uri=True)) as original:
                with closing(sqlite3.connect(target)) as database:
                    original.backup(database)
                    database.execute("PRAGMA journal_mode=DELETE").fetchall()
        for name in SECRET_FILES:
            shutil.copy2(sources[name], payload / name)
        for name in DIRECTORIES:
            if name in {"api_upload_jobs", "api_review_jobs"} and not sources[name].exists():
                (payload / name).mkdir()
                continue
            before = inventory(sources[name])
            shutil.copytree(sources[name], payload / name)
            if inventory(payload / name) != before:
                raise ValueError(f"复制期间数据发生变化：{name}")
        (staged / "manifest.json").write_text(
            json.dumps({"version": 1, "entries": inventory(payload)}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        verify(staged)
        publish(staged, destination)


def restore(snapshot, destination):
    entries = verify(snapshot)
    if snapshot.resolve() in destination.resolve().parents:
        raise ValueError("恢复目标不能位于快照目录内。")
    session_secret = destination.parent / "api-session.secret"
    if session_secret.exists():
        raise FileExistsError(f"恢复目标位置已存在会话密钥：{session_secret}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".kh-restore-", dir=destination.parent) as directory:
        staged = Path(directory) / "user_data"
        shutil.copytree(snapshot / "payload", staged)
        if inventory(staged) != entries:
            raise ValueError("恢复文件校验失败。")
        staged_secret = staged / "api-session.secret"
        secret_temp = session_secret.with_name(session_secret.name + ".restore-tmp")
        shutil.copy2(staged_secret, secret_temp)
        staged_secret.unlink()
        publish(staged, destination)
        secret_temp.rename(session_secret)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    create = commands.add_parser("backup")
    create.add_argument("--user-data", type=Path, required=True)
    create.add_argument("--snapshot", type=Path, required=True)
    create.add_argument("--offline", action="store_true", required=True, help="确认全部写入进程已停止")
    overrides = {
        "database": "sql.db",
        "tasks": "api_tasks.db",
        "session_secret": "api-session.secret",
        "files": "files",
        "docstore": "docstore",
        "vectorstore": "vectorstore",
        "upload_jobs": "api_upload_jobs",
    }
    for flag in overrides:
        create.add_argument(f"--{flag.replace('_', '-')}", dest=flag, type=Path)
    commands.add_parser("verify").add_argument("--snapshot", type=Path, required=True)
    recover = commands.add_parser("restore")
    recover.add_argument("--snapshot", type=Path, required=True)
    recover.add_argument("--user-data", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.action == "backup":
            source_overrides = {
                name: getattr(args, flag)
                for flag, name in overrides.items()
                if getattr(args, flag)
            }
            backup(args.user_data, args.snapshot, source_overrides)
        elif args.action == "verify":
            verify(args.snapshot)
        else:
            restore(args.snapshot, args.user_data)
    except (ValueError, OSError, sqlite3.Error) as error:
        parser.exit(1, f"操作失败：{error}\n")
    print("操作完成。")


if __name__ == "__main__":
    main()
