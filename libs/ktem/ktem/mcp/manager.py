"""Manager for MCP server configurations.

Provides CRUD operations on the MCPTable.
All tool building/discovery logic lives in kotaemon.agents.tools.mcp.
"""

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import MCPTable, engine
from ktem.security.model_secrets import protect_mcp_config, reveal_mcp_config

logger = logging.getLogger(__name__)

MCP_TOOL_PREFIX = "[MCP] "


class MCPManager:
    """Manages MCP server configurations stored in the database."""

    def __init__(self):
        self._configs: dict[str, dict] = {}
        self.load()

    def load(self):
        """Reload configurations from the database."""
        self._info = {}
        with Session(engine) as session:
            stmt = select(MCPTable)
            items = session.execute(stmt)
            for (item,) in items:
                self._info[item.name] = {
                    "name": item.name,
                    "config": reveal_mcp_config(item.config or {}),
                }
                protected = protect_mcp_config(item.config or {})
                if protected != (item.config or {}):
                    item.config = protected
                    session.add(item)
            session.commit()

    def info(self) -> dict:
        """Return all MCP server configurations."""
        return self._info

    def get(self, name: str) -> dict | None:
        """Get a single configuration by name."""
        return self._info.get(name)

    def add(self, name: str, config: dict):
        """Add a new MCP server configuration."""
        name = name.strip()
        if not name:
            raise ValueError("Name must not be empty")

        with Session(engine) as session:
            item = MCPTable(name=name, config=protect_mcp_config(config))
            session.add(item)
            session.commit()

        self.load()

    def update(self, name: str, config: dict):
        """Update an existing MCP server configuration."""
        if not name:
            raise ValueError("Name must not be empty")

        with Session(engine) as session:
            item = session.query(MCPTable).filter_by(name=name).first()
            if not item:
                raise ValueError(f"MCP server '{name}' not found")
            item.config = protect_mcp_config(config)  # type: ignore[assignment]
            session.commit()

        self.load()

    def delete(self, name: str):
        """Delete an MCP server configuration."""
        with Session(engine) as session:
            item = session.query(MCPTable).filter_by(name=name).first()
            if item:
                session.delete(item)
                session.commit()

        self.load()

    def list_registered_mcp_servers(self) -> list[str]:
        """Return tool choice names for all registered MCP servers."""
        return [f"{MCP_TOOL_PREFIX}{name}" for name in self._info]


mcp_manager = MCPManager()
