"""Turn a profile snapshot into pending advice. No network and no model."""

from __future__ import annotations

from typing import Any

_OPEN_TODO = frozenset({"pending", "in_progress"})
_DONE_TASK = frozenset({"done", "completed", "success", "error", "failed"})
_QUIET_SECONDS = 180


def _text(value: Any) -> str:
    return str(value or "").strip()


def _same_profile(row: dict[str, Any], profile: str) -> bool:
    owner = _text(row.get("profile"))
    return not owner or owner == profile


def _option(option_id: str, label: str) -> dict[str, str]:
    return {"id": option_id, "label": label}


def _episode(
    *,
    episode_id: str,
    profile: str,
    session_id: str,
    conversation_id: str,
    kind: str,
    text: str,
    options: list[dict[str, str]],
) -> dict[str, Any]:
    return {
        "id": episode_id,
        "profile": profile,
        "session_id": session_id,
        "conversation_id": conversation_id,
        "kind": kind,
        "text": text,
        "options": options,
        "state": "pending",
    }


def _question_options(row: dict[str, Any]) -> list[dict[str, str]]:
    raw = row.get("questions")
    if not isinstance(raw, list):
        raw = row.get("options") if isinstance(row.get("options"), list) else []
    options: list[dict[str, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        nested = item.get("options")
        if isinstance(nested, list) and nested:
            for choice in nested:
                if not isinstance(choice, dict):
                    continue
                label = _text(choice.get("label") or choice.get("text"))
                if label:
                    options.append(_option(_text(choice.get("id")) or label, label))
            continue
        label = _text(item.get("label") or item.get("prompt") or item.get("text"))
        if label:
            options.append(_option(_text(item.get("id")) or label, label))
    if options:
        return options[:3]
    return [_option("open", "Открыть")]


def _questions(profile: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict) or not _same_profile(row, profile):
            continue
        request_id = _text(row.get("request_id") or row.get("id"))
        question = _text(row.get("question") or row.get("text"))
        if not request_id or not question:
            continue
        session_id = _text(row.get("session_id") or row.get("conversation_id"))
        out.append(
            _episode(
                episode_id=f"ask:{request_id}",
                profile=profile,
                session_id=session_id,
                conversation_id=_text(row.get("conversation_id")),
                kind="ask",
                text=question,
                options=_question_options(row),
            )
        )
    return out


def _processes(profile: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict) or not _same_profile(row, profile):
            continue
        if row.get("running"):
            continue
        code = row.get("exit_code")
        if code in (None, 0, "0"):
            continue
        process_id = _text(row.get("id") or row.get("process_id"))
        if not process_id:
            continue
        label = _text(row.get("label") or row.get("command")) or process_id
        tail = _text(row.get("log_tail"))[:240]
        text = f"Процесс «{label}» завершился с ошибкой."
        if tail:
            text = f"{text} {tail}"
        session_id = _text(row.get("session_id") or row.get("conversation_id"))
        out.append(
            _episode(
                episode_id=f"process:{process_id}:exit",
                profile=profile,
                session_id=session_id,
                conversation_id=_text(row.get("conversation_id")),
                kind="process",
                text=text,
                options=[_option("open", "Открыть сессию")],
            )
        )
    return out


def _tasks(profile: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict) or not _same_profile(row, profile):
            continue
        status = _text(row.get("status")).lower()
        if status not in _DONE_TASK:
            continue
        task_id = _text(row.get("id") or row.get("task_id"))
        if not task_id:
            continue
        description = _text(row.get("description") or row.get("label")) or task_id
        failed = status in {"error", "failed"} or row.get("exit_code") not in (None, 0, "0")
        text = (
            f"Задача «{description}» завершилась с ошибкой."
            if failed
            else f"Задача «{description}» завершена."
        )
        session_id = _text(row.get("session_id") or row.get("conversation_id"))
        out.append(
            _episode(
                episode_id=f"task:{task_id}:done",
                profile=profile,
                session_id=session_id,
                conversation_id=_text(row.get("conversation_id")),
                kind="task",
                text=text,
                options=[_option("open", "Открыть сессию")],
            )
        )
    return out


def _todos(profile: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict) or not _same_profile(row, profile):
            continue
        if _text(row.get("status")).lower() not in _OPEN_TODO:
            continue
        try:
            quiet = float(row.get("quiet_seconds") or 0)
        except (TypeError, ValueError):
            quiet = 0
        if quiet < _QUIET_SECONDS:
            continue
        session_id = _text(row.get("session_id") or row.get("conversation_id"))
        if not session_id or session_id in seen:
            continue
        content = _text(row.get("content"))
        if not content:
            continue
        seen.add(session_id)
        item_id = _text(row.get("id")) or "item"
        out.append(
            _episode(
                episode_id=f"todo:{session_id}:{item_id}",
                profile=profile,
                session_id=session_id,
                conversation_id=_text(row.get("conversation_id")),
                kind="todo",
                text=f"Список дел стоит на пункте: {content}",
                options=[_option("continue", "Продолжить")],
            )
        )
    return out


def build_episodes(
    profile: str,
    *,
    questions: list[dict[str, Any]] | None = None,
    processes: list[dict[str, Any]] | None = None,
    tasks: list[dict[str, Any]] | None = None,
    todos: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Advice for one profile. Rows from any other profile are dropped."""
    name = _text(profile)
    if not name:
        return []
    episodes = []
    episodes.extend(_questions(name, questions or []))
    episodes.extend(_processes(name, processes or []))
    episodes.extend(_tasks(name, tasks or []))
    episodes.extend(_todos(name, todos or []))
    return episodes


def visible_episodes(
    episodes: list[dict[str, Any]],
    book: Any,
    now: float,
) -> list[dict[str, Any]]:
    """Hide decided tips. Keep a tip already on screen. Cap new ones."""
    visible: list[dict[str, Any]] = []
    fresh_sessions: set[str] = set()
    hour_count = book.shown_within(now, 3600) if book is not None else 0
    for episode in episodes:
        episode_id = _text(episode.get("id"))
        if not episode_id:
            continue
        state = book.state(episode_id) if book is not None else ""
        if state in {"accepted", "rejected"}:
            continue
        if book is not None and book.was_shown(episode_id):
            visible.append(episode)
            continue
        session_id = _text(episode.get("session_id"))
        if hour_count >= 3:
            continue
        if session_id and session_id in fresh_sessions:
            continue
        if book is not None and session_id and book.session_shown_within(session_id, now, 300):
            continue
        visible.append(episode)
        hour_count += 1
        if session_id:
            fresh_sessions.add(session_id)
    return visible
