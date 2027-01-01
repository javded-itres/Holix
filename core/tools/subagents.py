"""Tools for delegating work to background sub-agents (separate OS processes)."""

from __future__ import annotations

import json
import re
from typing import Any

from core.config_utils import is_subagents_enabled
from core.subagents.registry import list_available_subagents
from core.tools.base import BaseTool

# Names the Agents tab refuses. A profile is not created for these either.
_RESERVED_AGENT_NAMES = frozenset({"main", "default", "inherit", "parent"})


def custom_agent_prompt_rule() -> str:
    """Always-on rule: «создай агента» is a sub-agent, not a Holix profile."""
    return (
        "When the user asks to create, save, or reuse an agent "
        "(«создай агента», «новый агент», a specialist they will call again), "
        "call `save_custom_agent`. That stores a custom sub-agent on this profile. "
        "It appears in the Agents tab and can be started on its own in a chat, "
        "or with `delegate_to_subagent` when sub-agents are enabled. "
        "Do not run `holix profile create` and do not add a profile directory. "
        "A profile is a separate Holix identity, not an agent."
    )


def _profile_name(parent: Any) -> str | None:
    cfg = getattr(parent, "config", None)
    if cfg is None:
        return None
    return str(getattr(cfg, "profile_name", None) or "default")


def _agent(parent: Any):
    return parent


class DelegateToSubAgentTool(BaseTool):
    """Spawn a sub-agent in a background process; returns immediately."""

    def __init__(self, parent_agent: Any):
        super().__init__()
        self._parent = parent_agent
        self.name = "delegate_to_subagent"
        types = list_available_subagents(profile=_profile_name(parent_agent))
        custom = [a["name"] for a in types if not a.get("builtin")]
        builtin = [a["name"] for a in types if a.get("builtin")]
        type_hint = (
            ("Custom (prefer for SDD): " + ", ".join(custom) + ". " if custom else "")
            + "Built-in: "
            + ", ".join(builtin)
        )
        self.description = (
            "Delegate a task to a specialized sub-agent (background). Returns job_id — "
            "use wait_subagent_result. The child receives this session's indexed "
            "document cards and can search_document / read_document them; name the "
            "file and the question, do not paste the file. fork=true seeds the child "
            "with completed parent "
            "turns (isolated tools/PTY/todos); default is a fresh conversation. "
            "For SDD apply prefer sdd_apply/sdd_dispatch so "
            "assignees from tasks.md are used (do not replace coder-python with coder). "
            + type_hint
        )
        self.risk_level = "low"
        self.parameters = {
            "type": "object",
            "properties": {
                "agent_type": {
                    "type": "string",
                    "description": (
                        "Exact sub-agent type name from list_subagent_types "
                        "(custom names like coder-python, or built-ins). "
                        "For SDD tasks always use the tasks.md assignee string."
                    ),
                },
                "task": {
                    "type": "string",
                    "description": "Clear task description for the sub-agent",
                },
                "fork": {
                    "type": "boolean",
                    "description": (
                        "If true, seed the child with completed parent conversation "
                        "turns (isolated tools, PTY, todos). Default false = fresh spawn."
                    ),
                    "default": False,
                },
                "background": {
                    "type": "boolean",
                    "description": (
                        "If true, do not wait or poll. The result is injected into "
                        "this conversation when the child finishes. Pass paths the "
                        "child will edit so the parent does not write them."
                    ),
                    "default": False,
                },
                "paths": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Files the background child owns until it finishes.",
                },
            },
            "required": ["agent_type", "task"],
        }

    async def execute(
        self,
        agent_type: str,
        task: str,
        fork: bool = False,
        background: bool = False,
        paths: list[str] | None = None,
    ) -> str:
        agent = _agent(self._parent)
        cfg = getattr(agent, "config", None)
        if not is_subagents_enabled(cfg):
            return (
                "Error: sub-agents are disabled. Set enable_subagents: true in profile "
                "config.yaml or HOLIX_ENABLE_SUBAGENTS=true in ~/.holix/.env"
            )
        try:
            agent_type = agent_type.strip()
            task = task.strip()
            from core.subagents.resolve import resolve_subagent_type

            agent_type = resolve_subagent_type(agent_type, profile=_profile_name(agent))
            existing = agent.subagents.find_running_duplicate(agent_type, task)
            if existing is not None:
                return json.dumps(
                    {
                        "status": "already_running",
                        "job_id": existing.name,
                        "agent_type": agent_type,
                        "process_mode": existing.config.process_mode.value,
                        "process_id": existing.process_id,
                        "message": (
                            f"Sub-agent '{existing.name}' is already running this task. "
                            f"Call wait_subagent_result(job_id='{existing.name}') "
                            "instead of spawning a duplicate."
                        ),
                    },
                    ensure_ascii=False,
                )
            handle = await agent.subagents.spawn_typed(agent_type, task, fork=bool(fork))
            h, _ = handle
            if background:
                from core.subagents.background_claims import claim, watch
                from core.tools.execution_context import get_conversation_id

                conversation = get_conversation_id()
                profile = _profile_name(agent) or "default"
                claim(profile, conversation, h.name, paths)
                watch(
                    agent,
                    job_id=h.name,
                    profile=profile,
                    conversation_id=conversation,
                    timeout=getattr(h.config, "timeout", None),
                )
            fallback = (h.spawn_fallback_reason or "").strip()
            payload: dict[str, Any] = {
                "status": "spawned",
                "job_id": h.name,
                "agent_type": agent_type,
                "process_mode": h.config.process_mode.value,
                "process_id": h.process_id,
                "message": (
                    f"Sub-agent '{h.name}' started in the background. "
                    "Do not poll and do not edit its paths. "
                    "Its result is inserted into this conversation when it finishes."
                    if background
                    else (
                        f"Sub-agent '{h.name}' started in {h.config.process_mode.value} mode. "
                        f"Call wait_subagent_result(job_id='{h.name}') when you need the answer."
                    )
                ),
                "background": bool(background),
            }
            if bool(getattr(h.config, "fork", False)):
                payload["fork"] = True
                payload["seed_turns"] = len(getattr(h.config, "seed_messages", None) or [])
                payload["message"] = (
                    f"Sub-agent '{h.name}' forked from completed parent turns "
                    f"({payload['seed_turns']} messages) in {h.config.process_mode.value} mode. "
                    f"Call wait_subagent_result(job_id='{h.name}') when you need the answer."
                )
            if fallback:
                payload["fallback_from_process"] = True
                payload["fallback_reason"] = fallback
                payload["message"] = (
                    f"Sub-agent '{h.name}' is running in {h.config.process_mode.value} mode "
                    f"(OS-process spawn was unavailable: {fallback}). "
                    f"Call wait_subagent_result(job_id='{h.name}') when you need the answer."
                )
            if getattr(h, "followed_process", False) is True:
                payload["followed_process"] = True
                payload["studio_process_id"] = str(getattr(h, "studio_process_id", "") or "")
                payload["studio_process_run_id"] = str(
                    getattr(h, "studio_process_run_id", "") or ""
                )
                sdd = getattr(h, "studio_sdd", None)
                if isinstance(sdd, dict) and sdd:
                    payload["sdd"] = sdd
                wt = str(getattr(h, "studio_worktree", "") or "").strip()
                if not wt and isinstance(sdd, dict):
                    wt = str(sdd.get("worktree") or "").strip()
                if wt:
                    payload["worktree"] = wt
                payload["message"] = (
                    f"Sub-agent '{h.name}' is bound to Studio process "
                    f"{payload['studio_process_id'] or 'graph'}. "
                    f"Call wait_subagent_result(job_id='{h.name}') and do **not** "
                    "mark the SDD task done until that wait returns "
                    "(followed_process finished)."
                )
            if background and not payload.get("followed_process"):
                payload["message"] = (
                    f"Sub-agent '{h.name}' started in the background. "
                    "Do not poll and do not edit its paths. "
                    "Its result is inserted into this conversation when it finishes."
                )
            return json.dumps(payload, ensure_ascii=False)
        except Exception as e:
            return f"Error spawning sub-agent: {e}"


class WaitSubAgentResultTool(BaseTool):
    """Block until a delegated sub-agent finishes and return its response."""

    def __init__(self, parent_agent: Any):
        super().__init__()
        self._parent = parent_agent
        self.name = "wait_subagent_result"
        self.description = (
            "Wait for a sub-agent started via delegate_to_subagent / sdd_apply and "
            "return its result. If that agent is bound to a Studio process, this "
            "blocks until the **process** finishes — not the first child step. "
            "Do not treat an SDD task as done while followed_process is still running. "
            "job_id may be the bare name (e.g. coder-python) or full id "
            "(studio-123::coder-python). Use list_subagents to see running jobs."
        )
        self.risk_level = "no"
        self.parameters = {
            "type": "object",
            "properties": {
                "job_id": {
                    "type": "string",
                    "description": (
                        "Bare job name from delegate_to_subagent (e.g. coder-python) "
                        "or full id from list_subagents (e.g. studio-pid::coder-python)"
                    ),
                },
                "timeout_seconds": {
                    "type": "number",
                    "description": "Max seconds to wait (default: sub-agent timeout)",
                },
            },
            "required": ["job_id"],
        }

    async def execute(self, job_id: str, timeout_seconds: float | None = None) -> str:
        agent = _agent(self._parent)
        mgr = agent.subagents
        job_id = (job_id or "").strip()
        try:
            handle = mgr.get_handle(job_id)
            timeout = timeout_seconds
            if handle is not None:
                timeout = timeout_seconds or handle.config.timeout
            elif timeout is None:
                timeout = 3600.0
            # wait_for resolves owner::name and can poll the profile registry.
            result = await mgr.wait_for(job_id, timeout=timeout)
            payload: dict[str, Any] = {
                "job_id": job_id,
                "success": result.success,
                "response": result.response,
                "error": result.error,
                "duration_ms": result.duration_ms,
                "steps_taken": result.steps_taken,
            }
            handle = None
            get_handle = getattr(mgr, "get_handle", None)
            if callable(get_handle):
                try:
                    handle = get_handle(job_id)
                except Exception:
                    handle = None
            if handle is not None and getattr(handle, "followed_process", False) is True:
                pid = str(getattr(handle, "studio_process_id", "") or "")
                rid = str(getattr(handle, "studio_process_run_id", "") or "")
                sdd = getattr(handle, "studio_sdd", None)
                payload["followed_process"] = True
                payload["process_id"] = pid
                payload["run_id"] = rid
                if isinstance(sdd, dict) and sdd:
                    payload["sdd"] = sdd
                wt = str(getattr(handle, "studio_worktree", "") or "").strip()
                if not wt and isinstance(sdd, dict):
                    wt = str(sdd.get("worktree") or "").strip()
                if wt:
                    payload["worktree"] = wt
                pname = pid or "process"
                payload["message"] = (
                    f"Job ran as Studio process ({pname}). "
                    "The SDD originating task is complete only after this process finished."
                )
            return json.dumps(payload, ensure_ascii=False)
        except KeyError:
            try:
                summary = mgr.get_status_summary()
                known = [
                    str(a.get("id") or a.get("name") or "") for a in (summary.get("agents") or [])
                ]
                known = [k for k in known if k][:12]
            except Exception:
                known = []
            hint = (
                f" Known jobs: {', '.join(known)}."
                if known
                else " Call list_subagents() for current jobs."
            )
            return (
                f"Error: no sub-agent with job_id '{job_id}'.{hint} "
                "Use the bare name (coder-python) or full id (studio-…::coder-python)."
            )
        except TimeoutError as e:
            detail = (str(e) or "").strip() or "wait timed out"
            return (
                f"Error waiting for sub-agent '{job_id}': {detail}. "
                "If it is still running, call wait_subagent_result again "
                "or list_subagents; the job was not cancelled."
            )
        except Exception as e:
            detail = (str(e) or "").strip() or type(e).__name__
            return f"Error waiting for sub-agent '{job_id}': {detail}"


class ListSubAgentsTool(BaseTool):
    """List running and completed sub-agents for this session."""

    def __init__(self, parent_agent: Any):
        super().__init__()
        self._parent = parent_agent
        self.name = "list_subagents"
        self.description = (
            "List sub-agents spawned in this session (status, mode, task preview). "
            "Jobs with followed_process=true are Studio process waiters — the SDD "
            "task is not done until that job finishes."
        )
        self.risk_level = "no"
        self.parameters = {"type": "object", "properties": {}, "required": []}

    async def execute(self) -> str:
        summary = _agent(self._parent).subagents.get_status_summary()
        return json.dumps(summary, ensure_ascii=False)


class ListSubAgentTypesTool(BaseTool):
    """List built-in and custom sub-agent types available for SDD assignees / spawn."""

    def __init__(self, parent_agent: Any):
        super().__init__()
        self._parent = parent_agent
        self.name = "list_subagent_types"
        self.description = (
            "List available sub-agent types (built-in + custom for this profile). "
            "Use when assigning SDD tasks (mode subagents/hybrid) or choosing agent_type "
            "for delegate_to_subagent. Prefer custom types when they match the work; "
            "if none exist, use built-ins (coder, reviewer, …). Mode self does not need assignees."
        )
        self.risk_level = "no"
        self.parameters = {"type": "object", "properties": {}, "required": []}

    async def execute(self) -> str:
        profile = _profile_name(self._parent)
        types = list_available_subagents(profile=profile)
        custom = [t for t in types if not t.get("builtin")]
        return json.dumps(
            {
                "profile": profile,
                "types": types,
                "custom_count": len(custom),
                "hint": (
                    "For SDD propose: if custom_count>0 assign tasks to matching custom "
                    "types; else use built-ins. For apply mode self, assignees are ignored."
                ),
            },
            ensure_ascii=False,
        )


def _slug_agent_name(name: str) -> str:
    raw = (name or "").strip().lower()
    raw = re.sub(r"[\s/]+", "-", raw)
    raw = re.sub(r"[^a-z0-9_-]", "", raw)
    raw = re.sub(r"-{2,}", "-", raw).strip("-_")
    return raw


def _string_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        parts = re.split(r"[,;\n]+", value)
        return [part.strip() for part in parts if part.strip()]
    if isinstance(value, (list, tuple)):
        return [str(part).strip() for part in value if str(part).strip()]
    return []


def _flag(value: Any, *, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() not in {"0", "false", "no", "off"}
    return bool(value)


class SaveCustomAgentTool(BaseTool):
    """Write a reusable sub-agent into the Agents tab of this profile."""

    def __init__(self, parent_agent: Any):
        super().__init__()
        self._parent = parent_agent
        self.name = "save_custom_agent"
        self.description = (
            "Create or update a reusable custom sub-agent on this profile (Agents tab). "
            "Use when the user asks to create, save, or reuse an agent "
            "(создай агента, новый агент, a specialist they will call again). "
            "Do not run `holix profile create` and do not add a profile directory. "
            "A profile is a separate Holix identity, not an agent. "
            "The saved agent appears in the Agents tab and can be started on its own "
            "or with delegate_to_subagent."
        )
        self.risk_level = "low"
        self.parameters = {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": (
                        "Short latin slug, 2–48 chars, starts with a letter "
                        "(example: blender). Shown in the Agents tab."
                    ),
                },
                "description": {
                    "type": "string",
                    "description": "One line: what this agent is for.",
                },
                "system_prompt": {
                    "type": "string",
                    "description": (
                        "Role and procedure for this agent. Tell it to write files "
                        "in the current workspace, not in /tmp."
                    ),
                },
                "tools": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "Tool names. For an agent that creates files include "
                        "read_file, write_file, patch_file, list_directory, grep, "
                        "glob, terminal. Omit to use the default set."
                    ),
                },
                "skills": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Skill names. Empty with skills_inherit keeps every profile skill.",
                },
                "mcp_servers": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "MCP server names. Empty with mcp_inherit keeps the profile servers.",
                },
                "skills_inherit": {
                    "type": "boolean",
                    "description": "Use this profile's skills when skills is empty. Default true.",
                },
                "mcp_inherit": {
                    "type": "boolean",
                    "description": "Use this profile's MCP servers when mcp_servers is empty. Default true.",
                },
            },
            "required": ["name", "description", "system_prompt"],
        }

    async def execute(
        self,
        name: str,
        description: str = "",
        system_prompt: str = "",
        tools: Any = None,
        skills: Any = None,
        mcp_servers: Any = None,
        skills_inherit: bool | None = None,
        mcp_inherit: bool | None = None,
    ) -> str:
        from core.subagents.store import (
            DEFAULT_CUSTOM_TOOLS,
            CustomSubAgentType,
            SubAgentTypeStore,
            sync_custom_type_profile_bindings,
            validate_custom_type_name,
        )

        profile = _profile_name(self._parent) or "default"
        slug = _slug_agent_name(name)
        if slug in _RESERVED_AGENT_NAMES:
            return (
                f"Error: name '{slug}' is reserved for the main agent. "
                "Pick another slug. Do not create a Holix profile."
            )
        try:
            slug = validate_custom_type_name(slug)
        except ValueError as exc:
            return f"Error: {exc}. Do not create a Holix profile."
        role = (system_prompt or "").strip() or (description or "").strip()
        if not role:
            return (
                "Error: system_prompt or description is required so the agent has a role. "
                "Do not create a Holix profile."
            )
        chosen_tools = _string_list(tools) or list(DEFAULT_CUSTOM_TOOLS)
        custom = CustomSubAgentType.from_dict(
            {
                "name": slug,
                "description": (description or "").strip() or slug,
                "system_prompt": role,
                "tools": chosen_tools,
                "skills": _string_list(skills),
                "mcp_servers": _string_list(mcp_servers),
                "skills_inherit": _flag(skills_inherit, default=True),
                "mcp_inherit": _flag(mcp_inherit, default=True),
            }
        )
        try:
            saved = SubAgentTypeStore(profile).upsert(custom)
        except Exception as exc:
            return f"Error: could not save sub-agent '{slug}': {exc}"
        binding_note = ""
        # Default inherit with an empty skill/MCP list is already the profile
        # default. Skip the profile rewrite so a save cannot expand resolved
        # secrets or merged servers back into config.yaml.
        needs_binding = (
            bool(saved.skills)
            or bool(saved.mcp_servers)
            or not saved.skills_inherit
            or not saved.mcp_inherit
            or bool((saved.model_slot or "").strip())
            or bool((saved.external_cli_id or "").strip())
            or saved.max_tokens is not None
        )
        if needs_binding:
            try:
                sync_custom_type_profile_bindings(profile, saved)
            except Exception as exc:
                binding_note = f" Profile skill/MCP bindings were not updated: {exc}."
        return (
            f"Saved custom sub-agent '{saved.name}' on profile '{profile}'. "
            "It is in the Agents tab. Start it on its own in a chat, or call "
            f"delegate_to_subagent(agent_type='{saved.name}', task=...). "
            "A Holix profile was not created." + binding_note
        )


class TerminateSubAgentTool(BaseTool):
    """Cancel a running sub-agent."""

    def __init__(self, parent_agent: Any):
        super().__init__()
        self._parent = parent_agent
        self.name = "terminate_subagent"
        self.description = "Terminate a running sub-agent by job_id."
        self.risk_level = "medium"
        self.parameters = {
            "type": "object",
            "properties": {
                "job_id": {"type": "string", "description": "Sub-agent job id"},
            },
            "required": ["job_id"],
        }

    async def execute(self, job_id: str) -> str:
        ok = await _agent(self._parent).subagents.terminate(job_id.strip())
        return "terminated" if ok else f"could not terminate '{job_id}' (not running?)"


def register_custom_agent_tool(registry: Any, parent_agent: Any) -> None:
    """Agents-tab save. Stays available when background sub-agents are off."""
    registry.register(SaveCustomAgentTool(parent_agent))


def register_subagent_tools(registry: Any, parent_agent: Any) -> None:
    """Attach sub-agent tools to the main agent registry."""
    register_custom_agent_tool(registry, parent_agent)
    registry.register(DelegateToSubAgentTool(parent_agent))
    registry.register(WaitSubAgentResultTool(parent_agent))
    registry.register(ListSubAgentsTool(parent_agent))
    registry.register(ListSubAgentTypesTool(parent_agent))
    registry.register(TerminateSubAgentTool(parent_agent))
    from core.tools.site_research import ResearchSitePagesTool

    registry.register(ResearchSitePagesTool(parent_agent))
    from core.tools.subagent_control import SubagentControlTool

    registry.register(SubagentControlTool(parent_agent))
    from core.tools.sdd import register_sdd_dispatch_tool

    register_sdd_dispatch_tool(registry, parent_agent)
