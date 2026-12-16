import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError

from ktem.mcp.manager import mcp_manager
from ..dependencies import require_admin
from ..schemas import MCPServerConfig
from ktem.security.model_secrets import public_mcp_config

router = APIRouter(prefix="/admin/mcp-servers", tags=["mcp"])
logger = logging.getLogger(__name__)


def _public_config(name, config):
    safe_config = public_mcp_config(config)
    return {
        "name": name,
        "transport": safe_config.get("transport", "stdio"),
        "command": safe_config.get("command", "") if safe_config.get("transport", "stdio") == "stdio" else "",
        "url_configured": bool(config.get("url")) if config.get("transport") == "sse" else False,
        "args": safe_config.get("args", []),
        "enabled_tools": safe_config.get("enabled_tools", []),
        "environment_variables": sorted(config.get("env", {}).keys()),
    }


def _payload(model: MCPServerConfig):
    return model.model_dump(exclude={"name"}, exclude_none=True)


@router.get("")
def list_servers(admin=Depends(require_admin)):
    return [
        _public_config(name, entry.get("config") or {})
        for name, entry in mcp_manager.info().items()
    ]


@router.post("", status_code=201)
def add_server(payload: MCPServerConfig, admin=Depends(require_admin)):
    try:
        mcp_manager.add(payload.name, _payload(payload))
    except IntegrityError as error:
        raise HTTPException(409, "同名 MCP 服务已存在。") from error
    logger.info("Admin %s added MCP server %s", admin.username, payload.name)
    return _public_config(payload.name, _payload(payload))


@router.put("/{name}")
def update_server(name: str, payload: MCPServerConfig, admin=Depends(require_admin)):
    if payload.name != name:
        raise HTTPException(422, "路径名称必须与配置名称一致。")
    if mcp_manager.get(name) is None:
        raise HTTPException(404, "找不到 MCP 服务。")
    mcp_manager.update(name, _payload(payload))
    logger.info("Admin %s updated MCP server %s", admin.username, name)
    return _public_config(name, _payload(payload))


@router.delete("/{name}", status_code=204)
def remove_server(name: str, admin=Depends(require_admin)):
    if mcp_manager.get(name) is None:
        raise HTTPException(404, "找不到 MCP 服务。")
    mcp_manager.delete(name)
    logger.info("Admin %s removed MCP server %s", admin.username, name)
