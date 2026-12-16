import json

import sqlalchemy as sa
from alembic import op

revision = "20261215_mcp_config"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    connection = op.get_bind()
    inspector = sa.inspect(connection)
    if not inspector.has_table("mcp_table"):
        op.create_table("mcp_table", sa.Column("name", sa.String(), primary_key=True), sa.Column("config", sa.JSON()))
        return
    columns = {column["name"] for column in inspector.get_columns("mcp_table")}
    if "name" not in columns:
        raise ValueError("旧 MCP 表缺少 name 列。")
    fields = {"transport": str, "command": str, "args": list, "env": dict, "url": str, "enabled_tools": list}
    legacy_table = sa.Table("mcp_table", sa.MetaData(), autoload_with=connection)
    rows = connection.execute(sa.select(legacy_table)).mappings().all()
    converted = []
    for row in rows:
        config = {}
        for field, value_type in fields.items():
            value = row.get(field)
            if value is None:
                continue
            if value_type is not str and isinstance(value, str):
                value = json.loads(value)
            if not isinstance(value, value_type):
                raise ValueError(f"无法识别旧 MCP 字段类型：{field}")
            config[field] = value
        if not (config.get("command") or config.get("url")):
            raise ValueError("旧 MCP 配置缺少可识别的命令或地址。")
        converted.append((row["name"], config))

    if "config" not in columns:
        op.add_column("mcp_table", sa.Column("config", sa.JSON()))
    table = sa.Table("mcp_table", sa.MetaData(), autoload_with=connection)
    for name, config in converted:
        connection.execute(table.update().where(table.c.name == name).values(config=config))


def downgrade():
    raise RuntimeError("请从迁移前快照回退。")
