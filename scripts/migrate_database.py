import argparse
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from sqlalchemy import URL, create_engine


def migrate(database):
    database = database.resolve(strict=True)
    if not database.is_file():
        raise ValueError("请指定现有的 SQLite 文件。")
    configuration = Config()
    location = Path(__file__).resolve().parents[1] / "libs/ktem/migrations"
    configuration.set_main_option("script_location", str(location).replace("%", "%%"))
    engine = create_engine(URL.create("sqlite", database=str(database)))
    safety_copy = database.with_name(database.name + ".pre-migration")
    try:
        with engine.begin() as connection:
            current = set(MigrationContext.configure(connection).get_current_heads())
            if current == {"20261215_mcp_config"}:
                return None
            if current:
                raise ValueError(f"数据库迁移头版本无法识别：{sorted(current)}")
            if safety_copy.exists():
                stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
                safety_copy = database.with_name(f"{database.name}.pre-migration-{stamp}")
            source_uri = database.as_uri() + "?mode=ro"
            with closing(sqlite3.connect(source_uri, uri=True)) as source:
                with closing(sqlite3.connect(safety_copy)) as target:
                    source.backup(target)
            configuration.attributes["connection"] = connection
            command.upgrade(configuration, "head")
    except Exception:
        # Keep the pre-migration snapshot for diagnosis and manual recovery.
        raise
    finally:
        engine.dispose()
    return safety_copy if safety_copy.exists() else None


def main():
    parser = argparse.ArgumentParser(description="升级指定 SQLite 数据库")
    parser.add_argument("--sqlite", type=Path, required=True)
    parser.add_argument("--offline", action="store_true", required=True, help="确认全部写入进程已停止")
    args = parser.parse_args()
    safety_copy = migrate(args.sqlite)
    if safety_copy:
        print(f"数据库迁移完成。迁移前副本保存在：{safety_copy}")
    else:
        print("数据库已是最新版本。")


if __name__ == "__main__":
    main()
