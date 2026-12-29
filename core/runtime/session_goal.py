"""One session objective that stays active across turns.

While a goal is active the agent does not ask clarifying questions. Stop,
a denied confirmation, or an explicit report pauses or blocks it. A finished
turn that is still active continues once, up to ``goal_max_continuations``.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

_STATUSES = ("active", "paused", "blocked", "complete")
GOAL_MAX_CHARS = 8000
_LIMIT_NOTICE = "Цель остановлена лимитом продолжений, а не потому что она выполнена."


class GoalTooLong(ValueError):
    """The objective is longer than ``GOAL_MAX_CHARS``."""


@dataclass
class SessionGoal:
    objective: str
    status: str = "active"
    report: str = ""
    continuations: int = 0
    pending_steer: list[str] = field(default_factory=list)
    stop_reason: str = ""
    limit_announced: bool = False

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _path(profile: str) -> Path | None:
    try:
        from core.profile.names import profile_dir_for_name

        return profile_dir_for_name(profile) / "data" / "session_goals.json"
    except Exception:
        return None


def _load(profile: str) -> dict[str, Any]:
    path = _path(profile)
    if path is None or not path.is_file():
        return {"sessions": {}}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"sessions": {}}
    if not isinstance(payload, dict):
        return {"sessions": {}}
    payload.setdefault("sessions", {})
    return payload


def _save(profile: str, payload: dict[str, Any]) -> None:
    path = _path(profile)
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def get_goal(profile: str, conversation_id: str) -> SessionGoal | None:
    raw = (_load(profile).get("sessions") or {}).get(conversation_id or "default")
    if not isinstance(raw, dict):
        return None
    objective = str(raw.get("objective") or "").strip()
    if not objective:
        return None
    status = str(raw.get("status") or "active")
    if status not in _STATUSES:
        status = "active"
    steer = raw.get("pending_steer")
    if not isinstance(steer, list):
        steer = []
    return SessionGoal(
        objective=objective,
        status=status,
        report=str(raw.get("report") or ""),
        continuations=int(raw.get("continuations") or 0),
        pending_steer=[str(item).strip() for item in steer if str(item).strip()],
        stop_reason=str(raw.get("stop_reason") or ""),
        limit_announced=bool(raw.get("limit_announced")),
    )


def _put(profile: str, conversation_id: str, goal: SessionGoal | None) -> None:
    payload = _load(profile)
    sessions = payload.setdefault("sessions", {})
    key = conversation_id or "default"
    if goal is None:
        sessions.pop(key, None)
    else:
        sessions[key] = goal.as_dict()
    _save(profile, payload)


def start_goal(profile: str, conversation_id: str, objective: str) -> SessionGoal:
    text = objective.strip()
    if len(text) > GOAL_MAX_CHARS:
        raise GoalTooLong(f"goal is {len(text)} characters; the limit is {GOAL_MAX_CHARS}")
    goal = SessionGoal(objective=text, status="active")
    _put(profile, conversation_id, goal)
    return goal


def pause_goal(profile: str, conversation_id: str, reason: str = "") -> SessionGoal | None:
    goal = get_goal(profile, conversation_id)
    if goal is None or goal.status not in {"active", "paused"}:
        return goal
    goal.status = "paused"
    if reason:
        goal.report = reason.strip()
    if reason.strip() == "stopped":
        goal.stop_reason = "stopped"
    _put(profile, conversation_id, goal)
    return goal


def resume_goal(profile: str, conversation_id: str) -> SessionGoal | None:
    goal = get_goal(profile, conversation_id)
    if goal is None:
        return None
    goal.status = "active"
    _put(profile, conversation_id, goal)
    return goal


def clear_goal(profile: str, conversation_id: str) -> None:
    _put(profile, conversation_id, None)


def report_goal(
    profile: str,
    conversation_id: str,
    status: str,
    reason: str = "",
) -> SessionGoal | None:
    goal = get_goal(profile, conversation_id)
    if goal is None:
        return None
    wanted = status.strip().lower()
    if wanted not in {"complete", "blocked"}:
        wanted = "blocked"
    goal.status = wanted
    goal.report = reason.strip()
    goal.stop_reason = wanted
    _put(profile, conversation_id, goal)
    return goal


def push_goal_steer(profile: str, conversation_id: str, text: str) -> SessionGoal | None:
    """Remember an instruction for the running goal. The next tool boundary reads it."""
    note = (text or "").strip()
    goal = get_goal(profile, conversation_id)
    if goal is None or goal.status != "active" or not note:
        return None
    goal.pending_steer.append(note)
    _put(profile, conversation_id, goal)
    return goal


def drain_goal_steer(profile: str, conversation_id: str) -> list[str]:
    goal = get_goal(profile, conversation_id)
    if goal is None or not goal.pending_steer:
        return []
    notes = list(goal.pending_steer)
    goal.pending_steer = []
    _put(profile, conversation_id, goal)
    return notes


def goal_steer_pending(profile: str, conversation_id: str) -> bool:
    goal = get_goal(profile, conversation_id)
    return bool(goal and goal.status == "active" and goal.pending_steer)


def take_limit_notice(profile: str, conversation_id: str) -> str:
    """One sentence when the continuation budget ended the goal."""
    goal = get_goal(profile, conversation_id)
    if goal is None or goal.stop_reason != "limit" or goal.limit_announced:
        return ""
    goal.limit_announced = True
    _put(profile, conversation_id, goal)
    return _LIMIT_NOTICE


def questions_blocked(profile: str, conversation_id: str) -> bool:
    goal = get_goal(profile, conversation_id)
    return goal is not None and goal.status == "active"


def goal_prompt_block(profile: str | None, conversation_id: str | None) -> str:
    goal = get_goal(profile or "default", conversation_id or "default")
    if goal is None or goal.status != "active":
        return ""
    return (
        "## Session goal\n"
        f"Keep working until this objective is met or genuinely blocked: {goal.objective}\n"
        "Do not call ask_user. Decide safe reversible choices yourself. "
        "When the objective is met, call session_goal with action=report and "
        "status=complete. If you cannot proceed safely, report status=blocked."
    )


def max_continuations() -> int:
    raw = os.environ.get("HOLIX_GOAL_CONTINUATIONS", "").strip()
    if raw:
        try:
            return max(0, int(raw))
        except ValueError:
            return 1
    try:
        from config import settings

        return max(0, int(getattr(settings, "goal_max_continuations", 1) or 0))
    except Exception:
        return 1


def continuation_message(profile: str, conversation_id: str) -> str | None:
    """Next internal user text when an active goal still needs another turn."""
    goal = get_goal(profile, conversation_id)
    if goal is None or goal.status != "active":
        return None
    if goal.continuations >= max_continuations():
        goal.status = "blocked"
        goal.stop_reason = "limit"
        goal.report = "continuation budget exhausted"
        goal.limit_announced = False
        _put(profile, conversation_id, goal)
        return None
    notes = drain_goal_steer(profile, conversation_id)
    try:
        from core.runtime.turn_steer import current_steer

        box = current_steer()
        if box is not None and box.pending:
            notes.extend(box.drain())
    except Exception:
        pass
    goal = get_goal(profile, conversation_id)
    if goal is None or goal.status != "active":
        return None
    goal.continuations += 1
    _put(profile, conversation_id, goal)
    message = (
        f"Continue the session goal. Do not ask a clarifying question. Objective: {goal.objective}"
    )
    if notes:
        message += "\nNew instruction while the goal was running:\n" + "\n".join(notes)
    return message
