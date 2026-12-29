"""Session-lifetime MAX listeners for events that fire after the main turn."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from core.subagents.interaction_events import SubAgentQuestionEvent

logger = logging.getLogger(__name__)


def _register_max_advice(client: Any, session: Any) -> None:
    """One sink for this MAX chat. A later session id reuses the same function."""
    from core.attention.deliver import format_advice, register_advice_sink

    from integrations.max.models import reply_kwargs_for_session

    sink = getattr(session, "_advice_sink", None)
    if sink is None:

        async def _push(episode: dict[str, Any]) -> None:
            if str(episode.get("profile") or "") != str(getattr(session, "profile", "") or ""):
                return
            if str(episode.get("conversation_id") or "") != str(
                getattr(session, "conversation_id", "") or ""
            ):
                return
            await client.send_message(
                format_advice(episode)[:3900],
                **reply_kwargs_for_session(
                    user_id=int(getattr(session, "user_id", 0) or 0),
                    reply_user_id=getattr(session, "reply_user_id", None),
                    reply_chat_id=getattr(session, "reply_chat_id", None),
                    chat_type=getattr(session, "chat_type", None),
                ),
            )

        sink = _push
        session._advice_sink = sink
    register_advice_sink(
        str(getattr(session, "profile", "") or ""),
        str(getattr(session, "conversation_id", "") or ""),
        sink,
    )


def attach_max_background_events(client: Any, session: Any) -> None:
    _register_max_advice(client, session)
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
            logger.debug("unsubscribe previous MAX background listener failed", exc_info=True)

    def on_event(event: Any) -> None:
        if not isinstance(event, SubAgentQuestionEvent):
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            logger.warning(
                "MAX: no event loop for sub-agent question %s",
                getattr(event, "subagent_name", ""),
            )
            return
        loop.create_task(deliver_max_subagent_question(client, session, event))

    agent.events.subscribe(on_event)
    session._bg_event_cb = on_event
    session._bg_event_agent = agent

    from integrations.max.host import MaxHost
    from integrations.messenger.agent_task_wake import bind_messenger_agent_task_wake

    def _start(text: str) -> None:
        MaxHost(client, session)._start_agent_run(text)

    from integrations.max.live_presenter import MaxLivePresenter

    presenter = MaxLivePresenter(client, session)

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


async def deliver_max_subagent_question(client: Any, session: Any, event: Any) -> None:
    from integrations.max.keyboards import subagent_reply_keyboard
    from integrations.max.models import message_id_from_response, reply_kwargs_for_session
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

    request_id = str(getattr(event, "request_id", "") or "")
    if not mark_question_posted(session, request_id):
        return

    lang = messenger_locale(getattr(session, "profile", None) or "admin")
    name = str(getattr(event, "subagent_name", "") or "").strip() or "sub-agent"
    text = format_subagent_question_message(
        job_id=name,
        question=str(getattr(event, "question", "") or ""),
        context=str(getattr(event, "context", "") or ""),
        locale=lang,
        html=False,
    )
    tokens = tokens_for_jobs(session.subagent_reply_tokens, [name])
    kb = subagent_reply_keyboard(tokens, lang, option_rows=option_rows_for_event(session, event))
    try:
        payload = await client.send_message(
            text,
            attachments=[kb] if kb else None,
            **reply_kwargs_for_session(session),
        )
        remember_question_message(session, message_id_from_response(payload), name)
        logger.info("MAX sub-agent question delivered (job=%s, id=%s)", name, request_id)
    except Exception:
        logger.exception("MAX sub-agent question failed (job=%s)", name)
