"""Replace the short current-facts block after the user accepts."""

from __future__ import annotations

from typing import Any

from core.memory.core_block import clip_core_block, load_core_block, save_core_block
from core.tools.ask_user import parse_ask_user_reply
from core.tools.base import BaseTool
from core.tools.execution_context import (
    get_interaction_bridge,
    get_profile_name,
    get_subagent_name,
    get_tools_registry,
)
from core.tools.result import tool_err, tool_ok


class CoreMemoryTool(BaseTool):
    """Read or propose the block that is inserted into every turn."""

    def __init__(self) -> None:
        super().__init__()
        self.name = "core_memory"
        self.description = (
            "Read or replace the short current-facts block for this profile. "
            "The block is loaded in full on every turn and stays under 2048 characters. "
            "action=read returns it. action=propose asks the user before writing. "
            "Nothing is written when the user declines or when the session cannot ask."
        )
        self.risk_level = "no"
        self.parameters = {
            "type": "object",
            "additionalProperties": False,
            "required": ["action"],
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["read", "propose"],
                },
                "text": {
                    "type": "string",
                    "description": "Full replacement text for action=propose.",
                },
            },
        }

    async def execute(self, action: str = "read", text: str = "", **_: Any) -> str:
        profile = (get_profile_name() or "default").strip() or "default"
        wanted = (action or "read").strip().lower()
        if wanted == "read":
            return tool_ok(action="read", text=load_core_block(profile))
        if wanted != "propose":
            return tool_err("bad_action", "action must be read or propose")
        body = clip_core_block(text)
        if not body:
            return tool_err("empty", "text is required")
        if body == load_core_block(profile):
            return tool_ok(action="propose", stored=False, note="unchanged", text=body)
        bridge = _resolve_bridge()
        if bridge is None or not callable(getattr(bridge, "ask_user", None)):
            return tool_err(
                "no_bridge",
                "Cannot ask the user in this session. The current-facts block was not changed.",
                text=body,
            )
        ru = _locale(profile).startswith("ru")
        prompt = (
            "Заменить блок текущих фактов на этот текст?\n\n" + body
            if ru
            else "Replace the current-facts block with this text?\n\n" + body
        )
        question = {
            "id": "core_memory",
            "prompt": prompt,
            "header": "Memory",
            "allow_free_text": False,
            "multi_select": False,
            "options": [
                {"id": "yes", "label": "Заменить" if ru else "Replace"},
                {"id": "no", "label": "Оставить" if ru else "Keep"},
            ],
        }
        try:
            raw = await bridge.ask_user(
                get_subagent_name() or "main",
                prompt,
                context="",
                questions=[question],
            )
        except Exception as exc:
            return tool_err("error", str(exc))
        answers = parse_ask_user_reply(str(raw or ""), [question])
        if not _accepted(answers):
            return tool_ok(action="propose", stored=False, note="declined")
        saved = save_core_block(profile, body)
        return tool_ok(action="propose", stored=True, text=saved)


def _accepted(answers: dict[str, list[str]]) -> bool:
    values = [item.lower() for item in answers.get("core_memory", [])]
    return any(item in {"yes", "replace", "да", "заменить"} for item in values)


def _locale(profile: str) -> str:
    try:
        from core.i18n.locale import LocaleStore

        return LocaleStore(profile).get()
    except Exception:
        return "ru"


def _resolve_bridge() -> Any | None:
    bridge = get_interaction_bridge()
    if bridge is not None:
        return bridge
    registry = get_tools_registry()
    host = getattr(registry, "_host_agent", None) if registry is not None else None
    if host is None:
        return None
    return getattr(getattr(host, "subagents", None), "interactions", None)
