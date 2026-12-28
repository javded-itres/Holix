"""Per-request context for tool execution (conversation / sub-agent scoping)."""

from __future__ import annotations

from contextvars import ContextVar
from typing import Any

_conversation_id: ContextVar[str] = ContextVar("holix_conversation_id", default="default")
_subagent_name: ContextVar[str] = ContextVar("holix_subagent_name", default="")
_subagent_type: ContextVar[str] = ContextVar("holix_subagent_type", default="")
_interaction_bridge: ContextVar[Any] = ContextVar("holix_interaction_bridge", default=None)
_chat_delivery_bridge: ContextVar[Any] = ContextVar("holix_chat_delivery_bridge", default=None)
_memory_facade: ContextVar[Any] = ContextVar("holix_memory_facade", default=None)
_workspace_root: ContextVar[str | None] = ContextVar("holix_workspace_root", default=None)
_workspace_jail_enabled: ContextVar[bool] = ContextVar(
    "holix_workspace_jail_enabled", default=False
)
_full_paths_visible: ContextVar[bool] = ContextVar("holix_full_paths_visible", default=True)
_profile_name: ContextVar[str] = ContextVar("holix_profile_name", default="default")
_profile_scope_depth: ContextVar[int] = ContextVar("holix_profile_scope_depth", default=0)
_agent_emit: ContextVar[Any] = ContextVar("holix_agent_emit", default=None)
# Cooperative cancel: asyncio.Event set when the run should stop between tools.
_cancel_event: ContextVar[Any] = ContextVar("holix_cancel_event", default=None)
# Unattended (cron / background) — stricter tool policy.
_unattended_mode: ContextVar[bool] = ContextVar("holix_unattended_mode", default=False)
_tools_registry: ContextVar[Any] = ContextVar("holix_tools_registry", default=None)
_from_code_mode: ContextVar[bool] = ContextVar("holix_from_code_mode", default=False)
_agent_slot: ContextVar[str] = ContextVar("holix_agent_slot", default="main")
# Messenger operator: True = bot admin, False = end-user, None = not a messenger run.
_operator_actor: ContextVar[bool | None] = ContextVar("holix_operator_actor", default=None)
# Custom agent chosen for one dialogue turn (Agents tab). Scoped per task so two
# parallel dialogues never overwrite each other's role, MCP servers, or skills.
_agent_persona: ContextVar[str | None] = ContextVar("holix_agent_persona", default=None)
_mcp_assignments_override: ContextVar[Any] = ContextVar(
    "holix_mcp_assignments_override", default=None
)
_skill_allowlist_override: ContextVar[Any] = ContextVar(
    "holix_skill_allowlist_override", default=None
)


def get_tools_registry() -> Any | None:
    return _tools_registry.get()


def is_from_code_mode() -> bool:
    return bool(_from_code_mode.get())


def get_agent_slot() -> str:
    raw = str(_agent_slot.get() or "main").strip().lower()
    return raw or "main"


def agent_slot_scope(slot: str):
    key = str(slot or "main").strip().lower() or "main"
    return _agent_slot.set(key)


def reset_agent_slot_scope(token) -> None:
    _agent_slot.reset(token)


def get_agent_persona() -> str:
    """System-prompt section of the custom agent bound to this run ("" = none)."""
    return str(_agent_persona.get() or "")


def agent_persona_scope(persona: str):
    return _agent_persona.set(persona or "")


def reset_agent_persona_scope(token) -> None:
    _agent_persona.reset(token)


def get_mcp_assignments_override() -> dict[str, list[str]] | None:
    """Per-run MCP allowlist, or None to use the profile-wide assignments."""
    return _mcp_assignments_override.get()


def mcp_assignments_scope(assignments: dict[str, list[str]] | None):
    return _mcp_assignments_override.set(assignments)


def reset_mcp_assignments_scope(token) -> None:
    _mcp_assignments_override.reset(token)


def get_skill_allowlist_override() -> set[str] | None:
    """Per-run skill allowlist, or None to use the profile-wide assignments."""
    return _skill_allowlist_override.get()


def skill_allowlist_scope(names: set[str] | None):
    return _skill_allowlist_override.set(names)


def reset_skill_allowlist_scope(token) -> None:
    _skill_allowlist_override.reset(token)


def from_code_mode_scope(*, from_code_mode: bool = True):
    return _from_code_mode.set(bool(from_code_mode))


def reset_from_code_mode_scope(token) -> None:
    _from_code_mode.reset(token)


def tools_registry_scope(registry: Any):
    return _tools_registry.set(registry)


def reset_tools_registry_scope(token) -> None:
    _tools_registry.reset(token)


def get_conversation_id() -> str:
    return _conversation_id.get()


def get_subagent_name() -> str:
    return _subagent_name.get()


def get_subagent_type() -> str:
    return _subagent_type.get()


def get_interaction_bridge() -> Any | None:
    return _interaction_bridge.get()


def get_chat_delivery_bridge() -> Any | None:
    return _chat_delivery_bridge.get()


def get_memory_facade() -> Any | None:
    return _memory_facade.get()


def get_workspace_root() -> str | None:
    try:
        from core.sdd.change_workspace import overlay_workspace_root

        overlay = overlay_workspace_root()
    except Exception:
        overlay = None
    if overlay:
        return overlay
    try:
        from core.runtime.session_worktree import overlay_workspace

        session = overlay_workspace(get_profile_name(), get_conversation_id())
    except Exception:
        session = None
    if session:
        return session
    return _workspace_root.get()


def is_workspace_jail_enabled() -> bool:
    return _workspace_jail_enabled.get()


def is_full_paths_visible() -> bool:
    return _full_paths_visible.get()


def get_profile_name() -> str:
    return _profile_name.get()


def profile_scope_depth() -> int:
    """How many nested ``profile_scope`` frames are active on this task."""
    return _profile_scope_depth.get()


def profile_scope(profile_name: str):
    """Return token from ContextVar.set for use with reset_profile_scope."""
    _profile_scope_depth.set(_profile_scope_depth.get() + 1)
    return _profile_name.set(profile_name)


def reset_profile_scope(token) -> None:
    _profile_name.reset(token)
    _profile_scope_depth.set(max(0, _profile_scope_depth.get() - 1))


def paths_visibility_scope(*, full_paths_visible: bool):
    """Return token from ContextVar.set for use with reset_paths_visibility_scope."""
    return _full_paths_visible.set(full_paths_visible)


def reset_paths_visibility_scope(token) -> None:
    _full_paths_visible.reset(token)


def conversation_scope(conversation_id: str):
    """Return token from ContextVar.set for use with reset_conversation_scope."""
    return _conversation_id.set(conversation_id)


def reset_conversation_scope(token) -> None:
    _conversation_id.reset(token)


def chat_delivery_scope(bridge: Any):
    """Return token from ContextVar.set for use with reset_chat_delivery_scope."""
    return _chat_delivery_bridge.set(bridge)


def reset_chat_delivery_scope(token) -> None:
    _chat_delivery_bridge.reset(token)


def get_agent_emit() -> Any | None:
    return _agent_emit.get()


def get_cancel_event() -> Any | None:
    """Return the run cancel Event if one is bound for this context."""
    return _cancel_event.get()


def is_run_cancelled() -> bool:
    """True when cooperative cancel was requested for the current run."""
    ev = _cancel_event.get()
    if ev is None:
        return False
    try:
        return bool(ev.is_set())
    except Exception:
        return False


def cancel_scope(cancel_event: Any | None):
    """Bind a cancel Event for the duration of a run (token for reset)."""
    return _cancel_event.set(cancel_event)


def reset_cancel_scope(token) -> None:
    _cancel_event.reset(token)


def operator_scope(*, is_operator: bool):
    """Bind whether the current messenger (or local) actor may change system settings."""
    return _operator_actor.set(bool(is_operator))


def reset_operator_scope(token) -> None:
    _operator_actor.reset(token)


def is_operator_actor() -> bool | None:
    """True/False when a host bound the flag; None outside messenger/operator scope."""
    return _operator_actor.get()


def is_unattended_mode() -> bool:
    return bool(_unattended_mode.get())


def unattended_scope(*, unattended: bool = True):
    return _unattended_mode.set(bool(unattended))


def reset_unattended_scope(token) -> None:
    _unattended_mode.reset(token)


def agent_emit_scope(emit_fn: Any):
    """Return token for use with reset_agent_emit_scope."""
    return _agent_emit.set(emit_fn)


def reset_agent_emit_scope(token) -> None:
    _agent_emit.reset(token)


def memory_facade_scope(facade: Any):
    """Return token from ContextVar.set for use with reset_memory_facade_scope."""
    return _memory_facade.set(facade)


def reset_memory_facade_scope(token) -> None:
    _memory_facade.reset(token)


def workspace_scope(
    *,
    workspace_root: str | None = None,
    workspace_jail_enabled: bool = False,
):
    """Return tokens for workspace jail context."""
    return [
        ("root", _workspace_root.set(workspace_root)),
        ("jail", _workspace_jail_enabled.set(workspace_jail_enabled)),
    ]


def reset_workspace_scope(tokens) -> None:
    for key, token in reversed(tokens):
        if key == "root":
            _workspace_root.reset(token)
        elif key == "jail":
            _workspace_jail_enabled.reset(token)


def subagent_scope(
    subagent_name: str,
    *,
    subagent_type: str = "",
    interaction_bridge: Any = None,
):
    """Context manager tokens for sub-agent tool execution."""
    tokens = []
    tokens.append(("subagent", _subagent_name.set(subagent_name)))
    tokens.append(("subagent_type", _subagent_type.set(subagent_type or "")))
    if interaction_bridge is not None:
        tokens.append(("bridge", _interaction_bridge.set(interaction_bridge)))
    return tokens


def reset_subagent_scope(tokens) -> None:
    for key, token in reversed(tokens):
        if key == "subagent":
            _subagent_name.reset(token)
        elif key == "subagent_type":
            _subagent_type.reset(token)
        elif key == "bridge":
            _interaction_bridge.reset(token)
