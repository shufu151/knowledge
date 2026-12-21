"""Copy an existing local application SQLite database into an empty PostgreSQL database."""

import argparse
import hashlib
import json
import sqlite3
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from decouple import config
from sqlalchemy import Integer, MetaData, create_engine, func, inspect, select, text
from sqlalchemy.engine import make_url


def readonly_sqlite_engine(path: Path):
    uri = path.resolve().as_uri() + "?mode=ro"
    return create_engine(
        "sqlite://",
        creator=lambda: sqlite3.connect(uri, uri=True),
    )


def _stable_value(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, dict):
        return {str(key): _stable_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_stable_value(item) for item in value]
    return value


def table_fingerprint(connection, table, batch_size: int) -> tuple[int, str]:
    primary_key = list(table.primary_key.columns)
    if not primary_key:
        raise ValueError(f"表 {table.name} 缺少主键，无法执行逐行一致性校验。")
    statement = select(table).order_by(*primary_key)
    result = connection.execute(statement).mappings()
    digest = hashlib.sha256()
    count = 0
    while rows := result.fetchmany(batch_size):
        for row in rows:
            encoded = json.dumps(
                _stable_value(dict(row)),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
            digest.update(encoded)
            digest.update(b"\n")
            count += 1
    return count, digest.hexdigest()


def migrate(source_path: Path, target_url: str, batch_size: int = 500) -> dict[str, int]:
    source_path = source_path.resolve(strict=True)
    if not source_path.is_file():
        raise ValueError("源数据库必须是现有 SQLite 文件。")
    if batch_size < 1:
        raise ValueError("batch-size 必须大于 0。")

    parsed_url = make_url(target_url)
    if parsed_url.get_backend_name() != "postgresql":
        raise ValueError("目标连接必须是 PostgreSQL。")
    if parsed_url.drivername == "postgresql":
        parsed_url = parsed_url.set(drivername="postgresql+psycopg")

    target_engine = create_engine(parsed_url, pool_pre_ping=True)
    source_engine = readonly_sqlite_engine(source_path)
    try:
        with source_engine.connect() as source_connection:
            source_connection.exec_driver_sql("PRAGMA query_only = ON")
            if source_connection.exec_driver_sql("PRAGMA quick_check").scalar() != "ok":
                raise ValueError("SQLite quick_check 未通过，已停止迁移。")
            source_metadata = MetaData()
            source_metadata.reflect(bind=source_connection)
            if not source_metadata.tables:
                raise ValueError("源 SQLite 数据库没有可迁移的业务表。")

            table_names = set(source_metadata.tables)
            source_checksums = {
                name: table_fingerprint(source_connection, table, batch_size)
                for name, table in source_metadata.tables.items()
            }
            counts = {
                name: result[0]
                for name, result in source_checksums.items()
            }

            with target_engine.begin() as target_connection:
                existing_tables = set(inspect(target_connection).get_table_names())
                if existing_tables:
                    raise ValueError(
                        "目标 PostgreSQL 数据库必须为空。发现现有表："
                        + ", ".join(sorted(existing_tables))
                    )

                target_metadata = MetaData()
                target_metadata.reflect(bind=source_connection)
                target_metadata.create_all(target_connection)
                for table in target_metadata.sorted_tables:
                    source_table = source_metadata.tables[table.name]
                    result = source_connection.execute(select(source_table))
                    while rows := result.mappings().fetchmany(batch_size):
                        target_connection.execute(table.insert(), [dict(row) for row in rows])

                for table in target_metadata.sorted_tables:
                    for column in table.columns:
                        if not column.primary_key or not isinstance(column.type, Integer):
                            continue
                        maximum = target_connection.scalar(
                            select(func.max(column)).select_from(table)
                        )
                        if maximum is not None:
                            target_connection.execute(
                                text(
                                    "SELECT CASE WHEN pg_get_serial_sequence(:table_name, "
                                    ":column_name) IS NOT NULL THEN setval("
                                    "pg_get_serial_sequence(:table_name, :column_name), "
                                    ":maximum, true) END"
                                ),
                                {
                                    "table_name": table.name,
                                    "column_name": column.name,
                                    "maximum": maximum,
                                },
                            )

                for name in table_names:
                    actual_count, actual_checksum = table_fingerprint(
                        target_connection,
                        target_metadata.tables[name],
                        batch_size,
                    )
                    if (actual_count, actual_checksum) != source_checksums[name]:
                        raise ValueError(
                            f"表 {name} 的行数或内容校验失败，PostgreSQL 事务已回滚。"
                        )
        return counts
    finally:
        source_engine.dispose()
        target_engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sqlite", type=Path, required=True, help="现有 SQLite sql.db 文件")
    parser.add_argument(
        "--target-url",
        default=config("KH_DATABASE_URL", default=None),
        help="目标 PostgreSQL URL，默认读取 KH_DATABASE_URL",
    )
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument(
        "--offline",
        action="store_true",
        required=True,
        help="确认已停止所有会写入源 SQLite 数据库的服务和任务",
    )
    args = parser.parse_args()
    if not args.target_url:
        parser.error("请设置 KH_DATABASE_URL 或通过 --target-url 指定目标 PostgreSQL。")

    try:
        counts = migrate(args.sqlite, args.target_url, args.batch_size)
    except (OSError, sqlite3.Error, ValueError) as error:
        parser.exit(1, f"迁移失败，SQLite 源库保持不变：{error}\n")
    except Exception as error:
        if error.__class__.__module__.startswith(("psycopg", "sqlalchemy")):
            parser.exit(1, f"迁移失败，检查 PostgreSQL 地址、账号、权限及连接状态。\n{error}\n")
        raise

    print("SQLite 数据已复制到 PostgreSQL，源库未修改。")
    for name, count in sorted(counts.items()):
        print(f"{name}: {count} 行")


if __name__ == "__main__":
    main()
