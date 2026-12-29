"""Push a pending tip to the client that owns the session. Same profile only."""

from __future__ import annotations

import inspect
import logging
import re
from collections.abc import Awaitable, Callable
from typing import Any

from core.attention.collect import open_book

logger = logging.getLogger(__name__)

Sink = Callable[[dict[str, Any]], Awaitable[None] | None]
_sinks: dict[tuple[str, str], list[Sink]] = {}
_COMMAND = re.compile(r"^/advice\s+(accept|reject)\s+(\S+)(?:\s+(\S+))?\s*$", re.IGNORECASE)


def format_advice(episode: dict[str, Any]) -> str:
    """Text every client can show, with accept and reject commands."""
    lines = ["Совет", str(episode.get("text") or "").strip(), ""]
    episode_id = str(episode.get("id") or "")
    for index, option in enumerate(episode.get("options") or [], start=1):
        if not isinstance(option, dict):
            continue
        label = str(option.get("label") or "Принять")
        choice = str(option.get("id") or label)
        lines.append(f"{index}. {label} — /advice accept {episode_id} {choice}")
    lines.append(f"Отклонить — /advice reject {episode_id}")
    return "\n".join(lines)


def register_advice_sink(profile: str, conversation_id: str, sink: Sink) -> None:
    """Remember where a live session of this profile can be reached."""
    key = ((profile or "").strip(), (conversation_id or "").strip())
    if not key[0] or not key[1]:
        return
    bucket = _sinks.setdefault(key, [])
    if sink not in bucket:
        bucket.append(sink)


def rebind_advice_sink(session: Any) -> None:
    """Point the session's existing sink at its current profile and conversation."""
    sink = getattr(session, "_advice_sink", None)
    if sink is None:
        return
    register_advice_sink(
        str(getattr(session, "profile", "") or ""),
        str(getattr(session, "conversation_id", "") or ""),
        sink,
    )


async def deliver_episodes(profile: str, episodes: list[dict[str, Any]]) -> None:
    """Send only episodes that belong to this profile and this conversation."""
    name = (profile or "").strip()
    for episode in episodes:
        if str(episode.get("profile") or "") != name:
            continue
        conversation_id = str(episode.get("conversation_id") or "").strip()
        for sink in list(_sinks.get((name, conversation_id), [])):
            try:
                result = sink(episode)
                if inspect.isawaitable(result):
                    await result
            except Exception:
                logger.debug("advice delivery failed", exc_info=True)


async def try_advice_command(profile: str, text: str, agent: Any | None = None) -> str | None:
    """Accept writes the choice into the session. Reject writes nothing."""
    match = _COMMAND.match((text or "").strip())
    if match is None:
        return None
    action, episode_id, choice = match.group(1).lower(), match.group(2), match.group(3) or ""
    book = open_book(profile)
    episode = book.episode_for(episode_id)
    if episode is None or str(episode.get("profile") or "") != (profile or "").strip():
        return "Совет не найден в этом профиле."
    if book.state(episode_id) in {"accepted", "rejected"}:
        return "Этот совет уже решён."
    try:
        result = book.apply(episode, action, choice)
    except ValueError as exc:
        return str(exc)
    from core.attention.preview import release_preview

    release_preview(episode_id, action, choice)
    if action == "reject":
        return "Совет отклонён. В сессию он не записан."
    if not result.get("written"):
        return "Этот совет уже решён."
    conversation_id = str(episode.get("conversation_id") or "")
    if agent is None or not conversation_id:
        return "Совет принят, но записать его в сессию не удалось."
    try:
        await agent.memory.save_message(
            conversation_id,
            "user",
            str(result.get("text") or ""),
            {"type": "advice", "id": episode_id},
        )
    except Exception:
        logger.debug("advice was accepted but not stored", exc_info=True)
        return "Совет принят, но записать его в сессию не удалось."
    return "Совет принят и записан в сессию."
