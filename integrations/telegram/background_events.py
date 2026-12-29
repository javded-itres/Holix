"""Session-lifetime Telegram listeners for events that fire after the main turn."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from core.subagents.interaction_events import SubAgentQuestionEvent

logger = logging.getLogger(__name__)


def _register_telegram_advice(bot: Any, session: Any) -> None:
    """One sink for this chat. A later session id reuses the same function."""
    from core.attention.deliver import format_advice, register_advice_sink

    sink = getattr(session, "_advice_sink", None)
    if sink is None:

        async def _push(episode: dict[str, Any]) -> None:
            if str(episode.get("profile") or "") != str(getattr(session, "profile", "") or ""):
                return
            if str(episode.get("conversation_id") or "") != str(
                getattr(session, "conversation_id", "") or ""
            ):
                return
            await bot.send_message(getattr(session, "chat_id", None), format_advice(episode)[:3900])

        sink = _push
        session._advice_sink = sink
    register_advice_sink(
        str(getattr(session, "profile", "") or ""),
        str(getattr(session, "conversation_id", "") or ""),
        sink,
    )


def attach_telegram_background_events(bot: Any, session: Any) -> None:
    """Keep delivering sub-agent questions after agent.run() unsubscribes the live UI."""
    _register_telegram_advice(bot, session)
    agent = getattr(session, "agent", None)
    if agent is None or not getattr(agent, "events", None):
        return
    old_cb = getattr(session, "_bg_event_cb", None)
    old_agent = getattr(session, "_bg_event_agent", None)
    if old_cb is not None and old_agent is not None and old_agent is agent:
        return
    if old_cb is not None and old_agent is not None:
        try:
            old_agent.events.unsubscribe(old_cb)
        except Exception:
            logger.debug("unsubscribe previous telegram background listener failed", exc_info=True)

    def on_event(event: Any) -> None:
        if not isinstance(event, SubAgentQuestionEvent):
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            logger.warning(
                "Telegram: no event loop for sub-agent question %s",
                getattr(event, "subagent_name", ""),
            )
            return
        loop.create_task(deliver_telegram_subagent_question(bot, session, event))

    agent.events.subscribe(on_event)
    session._bg_event_cb = on_event
    session._bg_event_agent = agent

    from integrations.messenger.agent_task_wake import bind_messenger_agent_task_wake
    from integrations.telegram.host import TelegramHost

    def _start(text: str) -> None:
        TelegramHost(bot, session)._start_agent_run(text)

    from integrations.telegram.live_presenter import TelegramLivePresenter

    presenter = TelegramLivePresenter(bot, session)

    async def _pin(task: Any) -> None:
        await presenter.pin_agent_task_notice(
            str(getattr(task, "task_id", "") or ""),
            str(getattr(task, "description", "") or ""),
        )

    async def _unpin(task: Any) -> None:
        from integrations.messenger.generation_details import media_file_was_delivered

        task_id = str(getattr(task, "task_id", "") or "")
        if (
            media_file_was_delivered(getattr(task, "output", ""))
            and getattr(task, "exit_code", None) == 0
        ):
            await presenter.dismiss_agent_task_notice(task_id)
            return
        await presenter.unpin_agent_task_notice(
            task_id,
            label=str(getattr(task, "description", "") or ""),
            status=str(getattr(task, "status", "") or "completed"),
        )

    bind_messenger_agent_task_wake(session, start_run=_start, pin_task=_pin, unpin_task=_unpin)


async def deliver_telegram_subagent_question(bot: Any, session: Any, event: Any) -> None:
    """Post a dedicated chat message with job name, Russian chrome, and a Reply button."""
    from integrations.messenger.locale import messenger_locale
    from integrations.messenger.subagent_question_ui import (
        format_subagent_question_message,
        mark_question_posted,
    )
    from integrations.messenger.subagent_reply import (
        option_rows_for_event,
        remember_question_message,
        tokens_for_jobs,
    )
    from integrations.telegram.keyboards import subagent_reply_keyboard

    request_id = str(getattr(event, "request_id", "") or "")
    if not mark_question_posted(session, request_id):
        return

    lang = messenger_locale(getattr(session, "profile", None) or "admin")
    name = str(getattr(event, "subagent_name", "") or "").strip() or "sub-agent"
    html = format_subagent_question_message(
        job_id=name,
        question=str(getattr(event, "question", "") or ""),
        context=str(getattr(event, "context", "") or ""),
        locale=lang,
        html=True,
    )
    tokens = tokens_for_jobs(session.subagent_reply_tokens, [name])
    kb = subagent_reply_keyboard(tokens, lang, option_rows=option_rows_for_event(session, event))
    chat_id = getattr(session, "chat_id", None)
    try:
        msg = await bot.send_message(
            chat_id,
            html,
            parse_mode="HTML",
            reply_markup=kb,
        )
        remember_question_message(session, getattr(msg, "message_id", None), name)
        logger.info(
            "Telegram sub-agent question delivered (chat=%s, job=%s, id=%s)",
            chat_id,
            name,
            request_id,
        )
        return
    except Exception:
        logger.exception(
            "Telegram HTML sub-agent question failed (chat=%s, job=%s)",
            chat_id,
            name,
        )

    plain = format_subagent_question_message(
        job_id=name,
        question=str(getattr(event, "question", "") or ""),
        context=str(getattr(event, "context", "") or ""),
        locale=lang,
        html=False,
    )
    try:
        msg = await bot.send_message(chat_id, plain[:3900], reply_markup=kb)
        remember_question_message(session, getattr(msg, "message_id", None), name)
    except Exception:
        logger.exception(
            "Telegram plain sub-agent question failed (chat=%s, job=%s)",
            chat_id,
            name,
        )
