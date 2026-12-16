from ktem.db.engine import engine
import json
from sqlalchemy import JSON, Column, String
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


class BaseMCPTable(Base):
    """Base table to store MCP server configurations"""

    __abstract__ = True

    name = Column(String, primary_key=True, unique=True)
    config = Column(JSON, default={})  # Full JSON config for the MCP server


class MCPTable(BaseMCPTable):
    __tablename__ = "mcp_table"


# Do not drop an existing table when an older schema is detected. Dropping it
# silently loses administrator configured MCP servers. Schema changes must be
# handled through an explicit migration.
_inspector = sa_inspect(engine)
if _inspector.has_table("mcp_table"):
    _columns = {col["name"] for col in _inspector.get_columns("mcp_table")}
    if "config" not in _columns:
        # A small in-place compatibility upgrade lets existing deployments
        # import the API before the explicit Alembic command is run. Existing
        # legacy columns are retained and copied into the new JSON field.
        with engine.begin() as connection:
            connection.exec_driver_sql("ALTER TABLE mcp_table ADD COLUMN config JSON")
            columns = {col["name"] for col in sa_inspect(connection).get_columns("mcp_table")}
            for row in connection.exec_driver_sql("SELECT * FROM mcp_table").mappings():
                config = {}
                for field in ("transport", "command", "url"):
                    if field in columns and row[field] is not None:
                        config[field] = row[field]
                for field in ("args", "env", "enabled_tools"):
                    if field in columns and row[field] is not None:
                        value = row[field]
                        if isinstance(value, str):
                            value = json.loads(value)
                        config[field] = value
                connection.exec_driver_sql(
                    "UPDATE mcp_table SET config = :config WHERE name = :name",
                    {"config": json.dumps(config), "name": row["name"]},
                )

MCPTable.metadata.create_all(engine)
