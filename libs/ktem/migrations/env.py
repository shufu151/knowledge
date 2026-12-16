from alembic import context

config = context.config
connection = config.attributes.get("connection")

if context.is_offline_mode() or connection is None:
    raise RuntimeError("请通过 scripts/migrate_database.py 在线迁移指定 SQLite 数据库。")

context.configure(connection=connection)
with context.begin_transaction():
    context.run_migrations()
