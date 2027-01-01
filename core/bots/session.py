"""Run a scheduled bot on its own live dialogue.

The private chat ``bot-<id>`` is a normal voice session of the gateway agent.
Tool cards, memory, and context compression stay on that conversation. A fresh
agent is only the fallback when this process has no gateway session.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
from typing import Any

logger = logging.getLogger(__name__)

_SHOWN = "Запуск по расписанию"


class BotBusy(Exception):
    """This bot's chat is already in a turn. The scheduler should retry."""


def bot_chat_busy(profile: str, conversation_id: str) -> bool:
    """True when the bot's live chat is already answering."""
    session = _session(profile, conversation_id)
    if session is None:
        return False
    turn = getattr(session, "_turn", None)
    return turn is not None and not turn.done()


async def play_bot_turn(
    profile: str,
    conversation_id: str,
    prompt: str,
    *,
    shown: str = _SHOWN,
) -> str | None:
    """Play one standing order in the bot's chat.

    The return is the reply text. ``None`` means no live session was available.
    ``BotBusy`` means a turn is already running, so nothing was started.
    """
    text = (prompt or "").strip()
    if not text:
        return ""
    if bot_chat_busy(profile, conversation_id):
        raise BotBusy(conversation_id)
    session = _session(profile, conversation_id)
    created = False
    if session is None:
        opened = await _open_bot_session(profile, conversation_id)
        if opened is None:
            return None
        session, created = opened
        if bot_chat_busy(profile, conversation_id):
            raise BotBusy(conversation_id)
    return await _drive(session, text, shown=(shown or _SHOWN).strip(), created=created)


def _session(profile: str, conversation_id: str) -> Any:
    from core.bots.chat import _live_session

    return _live_session(profile, conversation_id)


async def _open_bot_session(profile: str, conversation_id: str) -> tuple[Any, bool] | None:
    """Join the gateway dialogue. Tests do not start a real agent."""
    if "pytest" in sys.modules and os.environ.get("HOLIX_BOT_SESSION") != "1":
        return None
    try:
        from api.gateway import app
    except Exception:
        logger.debug("bot session has no gateway", exc_info=True)
        return None
    container = getattr(getattr(app, "state", None), "dishka_container", None)
    if container is None:
        return None
    from core.voice.rooms import rooms

    created = False

    async def build() -> Any:
        nonlocal created
        created = True
        from api.routers.voice_live import session_for_profile

        # Desktop sends 24000. A later join keeps this session's rate.
        return await session_for_profile(
            container,
            profile=profile or "default",
            conversation_id=conversation_id,
            sample_rate=24000,
            confirm_tools=False,
            autonomous=True,
        )

    try:
        session = await rooms.acquire(profile, "local", build, conversation_id)
    except Exception:
        logger.debug("bot session did not open", exc_info=True)
        return None
    return session, created


async def _drive(session: Any, prompt: str, *, shown: str, created: bool) -> str:
    turn = getattr(session, "_turn", None)
    if turn is not None and not turn.done():
        raise BotBusy(getattr(session, "conversation_id", ""))
    if created and hasattr(session, "set_text_only"):
        # A headless run must not speak. An open call keeps its own setting.
        session.set_text_only(True)
    hooks = getattr(session, "hooks", None)
    previous_mode = getattr(hooks, "forced_mode", None) if hooks is not None else None
    previous_exec = getattr(session, "execution_mode", None)
    index, prior = _agent_mark(session)
    subscribe = getattr(session, "subscribe", None)
    queue = subscribe() if subscribe is not None else None
    try:
        session.submit_text(prompt, mode="react", shown=shown)
        task = getattr(session, "_turn", None)
        if task is None:
            return ""
        try:
            await task
        except asyncio.CancelledError:
            current = asyncio.current_task()
            if current is not None and current.cancelling():
                raise
            return _agent_since(session, index, prior)
        error = _queued_error(queue)
        if error:
            raise RuntimeError(error)
        return _agent_since(session, index, prior)
    finally:
        if queue is not None:
            unsubscribe = getattr(session, "unsubscribe", None)
            if unsubscribe is not None:
                unsubscribe(queue)
        # A newer user turn may have chosen its own mode. Put the old one back
        # only when this run still owns the pin.
        if hooks is not None and previous_mode is not None:
            if getattr(hooks, "forced_mode", None) == "react":
                hooks.forced_mode = previous_mode
        if previous_exec is not None and getattr(session, "execution_mode", None) == "react":
            session.execution_mode = previous_exec


def _agent_mark(session: Any) -> tuple[int, str]:
    """Where this turn's reply starts. An unfinished bubble keeps growing."""
    story = list(getattr(session, "_story", None) or [])
    if (
        story
        and getattr(story[-1], "type", "") == "agent"
        and not getattr(story[-1], "final", False)
    ):
        return len(story) - 1, str(getattr(story[-1], "text", "") or "")
    return len(story), ""


def _agent_since(session: Any, index: int, prior: str) -> str:
    story = list(getattr(session, "_story", None) or [])
    text = ""
    for event in reversed(story[index:]):
        if getattr(event, "type", "") == "agent" and getattr(event, "final", False):
            text = str(getattr(event, "text", "") or "")
            break
    if prior and text.startswith(prior):
        return text[len(prior) :].strip()
    return text.strip()


def _queued_error(queue: Any) -> str:
    if queue is None:
        return ""
    error = ""
    while True:
        try:
            event = queue.get_nowait()
        except asyncio.QueueEmpty:
            break
        if event is None:
            continue
        if getattr(event, "type", "") == "error" and str(getattr(event, "text", "") or "").strip():
            error = str(event.text).strip()
    return error
