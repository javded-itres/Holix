"""Read one profile's live sessions into the advice snapshot."""

from __future__ import annotations

import time
from typing import Any

from core.attention.feed import build_episodes, visible_episodes
from core.attention.store import DecisionBook


def book_path(profile: str):
    from core.profile.service import ProfileManager

    return ProfileManager().get_profile_dir(profile) / "attention.json"


def open_book(profile: str) -> DecisionBook:
    return DecisionBook(book_path(profile))


def _session_index(sessions: list[Any]) -> dict[str, str]:
    index: dict[str, str] = {}
    for session in sessions:
        conversation_id = str(getattr(session, "conversation_id", "") or "")
        session_id = str(getattr(session, "id", "") or "")
        if conversation_id and session_id:
            index[conversation_id] = session_id
    return index


def _questions_from_agent(
    agent: Any, profile: str, sessions: dict[str, str]
) -> list[dict[str, Any]]:
    bridge = getattr(getattr(agent, "subagents", None), "interactions", None)
    if bridge is None or not hasattr(bridge, "pending_question_ids"):
        return []
    meta = getattr(bridge, "_question_meta", {}) or {}
    rows: list[dict[str, Any]] = []
    for request_id in list(bridge.pending_question_ids):
        item = meta.get(request_id) or {}
        conversation_id = str(item.get("conversation_id") or "")
        rows.append(
            {
                "profile": profile,
                "request_id": request_id,
                "question": item.get("question") or "",
                "questions": item.get("questions") or [],
                "conversation_id": conversation_id,
                "session_id": sessions.get(conversation_id, conversation_id),
            }
        )
    return rows


def _process_rows(profile: str, sessions: dict[str, str]) -> list[dict[str, Any]]:
    try:
        from core.runtime.background_process import get_background_process_registry
        from core.runtime.background_process_health import tail_log_file
    except Exception:
        return []
    registry = get_background_process_registry(profile)
    rows: list[dict[str, Any]] = []
    for record in registry.list_for_profile(profile=profile):
        if str(record.profile or "") != profile:
            continue
        code = None
        popen = getattr(record, "_popen", None)
        if popen is not None:
            try:
                code = popen.poll()
            except Exception:
                code = None
        conversation_id = str(record.conversation_id or "")
        tail = ""
        if record.log_path and not record.is_running():
            try:
                tail = tail_log_file(record.log_path, max_lines=8)
            except Exception:
                tail = ""
        rows.append(
            {
                "profile": profile,
                "id": record.process_id,
                "label": record.label,
                "command": record.command,
                "running": record.is_running(),
                "exit_code": code,
                "log_tail": tail,
                "conversation_id": conversation_id,
                "session_id": sessions.get(conversation_id, conversation_id),
            }
        )
    return rows


def _task_rows(profile: str, sessions: list[Any]) -> list[dict[str, Any]]:
    try:
        from core.runtime.agent_tasks import get_agent_task_registry
    except Exception:
        return []
    registry = get_agent_task_registry()
    rows: list[dict[str, Any]] = []
    for session in sessions:
        conversation_id = str(getattr(session, "conversation_id", "") or "")
        session_id = str(getattr(session, "id", "") or "")
        if not conversation_id:
            continue
        try:
            snapshot = registry.snapshot(profile=profile, conversation_id=conversation_id)
        except Exception:
            continue
        for item in snapshot:
            if not isinstance(item, dict):
                continue
            rows.append(
                {
                    "profile": profile,
                    "id": item.get("task_id"),
                    "description": item.get("description"),
                    "status": item.get("status"),
                    "exit_code": item.get("exit_code"),
                    "conversation_id": conversation_id,
                    "session_id": session_id,
                }
            )
    return rows


def _todo_rows(profile: str, sessions: list[Any], now: float) -> list[dict[str, Any]]:
    try:
        from core.runtime.todo_list import get_todos
    except Exception:
        return []
    rows: list[dict[str, Any]] = []
    for session in sessions:
        conversation_id = str(getattr(session, "conversation_id", "") or "")
        session_id = str(getattr(session, "id", "") or "")
        if not conversation_id:
            continue
        try:
            items = get_todos(profile, conversation_id)
        except Exception:
            continue
        quiet = max(0.0, now - float(getattr(session, "updated_at", now) or now))
        for item in items:
            rows.append(
                {
                    "profile": profile,
                    "id": getattr(item, "id", ""),
                    "content": getattr(item, "content", ""),
                    "status": getattr(item, "status", ""),
                    "quiet_seconds": quiet,
                    "conversation_id": conversation_id,
                    "session_id": session_id,
                }
            )
    return rows


def collect_episodes(
    profile: str,
    sessions: list[Any],
    agent: Any | None,
    book: DecisionBook,
    now: float | None = None,
) -> list[dict[str, Any]]:
    """Episodes the profile may see. Disabled books return an empty list."""
    if not book.enabled:
        return []
    stamp = time.time() if now is None else now
    owned = [
        session for session in sessions if str(getattr(session, "profile", "") or "") == profile
    ]
    index = _session_index(owned)
    episodes = build_episodes(
        profile,
        questions=_questions_from_agent(agent, profile, index) if agent is not None else [],
        processes=_process_rows(profile, index),
        tasks=_task_rows(profile, owned),
        todos=_todo_rows(profile, owned, stamp),
    )
    visible = visible_episodes(episodes, book, stamp)
    book.mark_shown(visible, stamp)
    previews = book.pending_previews()
    seen = {str(episode.get("id") or "") for episode in previews}
    return previews + [episode for episode in visible if str(episode.get("id") or "") not in seen]


def find_episode(
    profile: str, sessions: list[Any], agent: Any | None, episode_id: str
) -> dict[str, Any] | None:
    """Look up one tip, including ones already shown, still inside this profile."""
    owned = [
        session for session in sessions if str(getattr(session, "profile", "") or "") == profile
    ]
    index = _session_index(owned)
    episodes = build_episodes(
        profile,
        questions=_questions_from_agent(agent, profile, index) if agent is not None else [],
        processes=_process_rows(profile, index),
        tasks=_task_rows(profile, owned),
        todos=_todo_rows(profile, owned, time.time()),
    )
    for episode in episodes:
        if episode.get("id") == episode_id and episode.get("profile") == profile:
            return episode
    saved = open_book(profile).episode_for(episode_id)
    if isinstance(saved, dict) and str(saved.get("profile") or "") == profile:
        return saved
    return None
