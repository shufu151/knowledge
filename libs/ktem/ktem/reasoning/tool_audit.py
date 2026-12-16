import hashlib
import json
import logging
from time import perf_counter

from kotaemon.agents.tools import BaseTool

from ktem.api import task_store

logger = logging.getLogger(__name__)


class AuditedTool(BaseTool):
    """Record tool usage without persisting raw arguments or results."""

    inner: BaseTool
    owner_id: str
    conversation_id: str

    def _run_tool(self, tool_input, **kwargs):
        encoded = json.dumps(tool_input, ensure_ascii=False, sort_keys=True, default=str).encode()
        argument_hash = hashlib.sha256(encoded).hexdigest()
        started = perf_counter()
        succeeded = False
        try:
            result = self.inner.run(tool_input, **kwargs)
            succeeded = True
            return result
        finally:
            elapsed_ms = int((perf_counter() - started) * 1000)
            try:
                task_store.record_tool_call(
                    self.owner_id, self.conversation_id, self.inner.name,
                    argument_hash, succeeded, elapsed_ms,
                )
            except Exception:
                logger.exception("Could not persist tool audit event")


def audit_tools(tools, owner_id: str, conversation_id: str):
    return [
        AuditedTool(
            name=tool.name,
            description=tool.description,
            args_schema=tool.args_schema,
            inner=tool,
            owner_id=owner_id,
            conversation_id=conversation_id,
        )
        for tool in tools
    ]
