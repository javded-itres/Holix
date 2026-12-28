"""Store a semantic fact with the conversation and message it came from."""

from __future__ import annotations

from typing import Any

from core.tools.base import BaseTool
from core.tools.execution_context import get_conversation_id, get_memory_facade, get_profile_name
from core.tools.result import tool_err, tool_ok


class RememberFactTool(BaseTool):
    """Write the current value of a fact and keep the previous value."""

    def __init__(self) -> None:
        super().__init__()
        self.name = "remember_fact"
        self.description = (
            "Store one current fact for this profile. A changed value closes the "
            "previous one: it stays searchable by date and is not deleted. The "
            "fact records this conversation and the user message it came from. "
            "action=history lists closed values. action=as_of returns the value "
            "that was valid at an ISO time. Use core_memory for the short block "
            "that is loaded on every turn."
        )
        self.risk_level = "no"
        self.parameters = {
            "type": "object",
            "additionalProperties": False,
            "required": ["key"],
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["store", "history", "as_of"],
                    "description": "store writes the current value. history and as_of only read.",
                },
                "key": {"type": "string", "description": "Stable fact id, such as gateway_port."},
                "content": {"type": "string", "description": "Current value. Required for store."},
                "message_ref": {
                    "type": "string",
                    "description": "Optional message id. Default is the latest user message.",
                },
                "at": {
                    "type": "string",
                    "description": "ISO time for action=as_of.",
                },
            },
        }

    async def execute(
        self,
        key: str = "",
        content: str = "",
        action: str = "store",
        message_ref: str = "",
        at: str = "",
        **_: Any,
    ) -> str:
        fact_key = (key or "").strip()
        if not fact_key:
            return tool_err("bad_key", "key is required")
        memory = _resolve_memory()
        try:
            semantic = memory.semantic
        except Exception:
            return tool_err("memory_disabled", "Long-term memory is disabled for this profile.")
        wanted = (action or "store").strip().lower()
        if wanted == "history":
            rows = await semantic.list_history(fact_key)
            return tool_ok(action="history", key=fact_key, history=rows)
        if wanted == "as_of":
            row = await semantic.fact_as_of(fact_key, at)
            if row is None:
                return tool_err("not_found", "No value was valid at that time.", key=fact_key)
            return tool_ok(action="as_of", fact=row)
        if wanted != "store":
            return tool_err("bad_action", "action must be store, history, or as_of")
        body = (content or "").strip()
        if not body:
            return tool_err("bad_content", "content is required")
        conversation_id = str(get_conversation_id() or "").strip()
        ref = (message_ref or "").strip() or await _latest_user_ref(memory, conversation_id)
        await semantic.store_fact(
            fact_key,
            body,
            source=conversation_id or "remember_fact",
            conversation_id=conversation_id,
            message_ref=ref,
        )
        fact = await semantic.get_fact(fact_key)
        history = await semantic.list_history(fact_key)
        closed = str(history[0].get("content") or "") if history else ""
        return tool_ok(
            action="store",
            key=fact_key,
            valid_from=str((fact or {}).get("valid_from") or ""),
            conversation_id=conversation_id,
            message_ref=ref,
            closed=closed,
        )


async def _latest_user_ref(memory: Any, conversation_id: str) -> str:
    if not conversation_id:
        return ""
    conversations = getattr(memory, "conversations", None)
    latest = getattr(conversations, "latest_user_message_id", None)
    if not callable(latest):
        return ""
    try:
        message_id = await latest(conversation_id)
    except Exception:
        return ""
    if not message_id:
        return ""
    return f"m{message_id}"


def _resolve_memory() -> Any:
    facade = get_memory_facade()
    if facade is not None:
        return facade
    from core.di import resolve_runtime_config
    from core.memory.facade import MemoryFacade
    from core.profile import ProfileManager

    profile_name = (get_profile_name() or "").strip()
    if profile_name:
        manager = ProfileManager()
        if manager.profile_exists(profile_name):
            return MemoryFacade(resolve_runtime_config(manager.load_profile(profile_name)))
    return MemoryFacade(resolve_runtime_config())
