"""Single Telegram message updated via editMessageText."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Coroutine
from typing import TYPE_CHECKING, Any

from core.presenters.final_content import (
    is_placeholder_final,
    resolve_messenger_final_content,
)

from integrations.telegram.markdown import (
    escape_html,
    markdown_to_telegram_html,
    plain_to_telegram_html,
    split_telegram_html,
    truncate_telegram_html,
)
from integrations.telegram.render import buffer_to_telegram_html
from integrations.telegram.send_once import SendMaybeDelivered, send_message_once

if TYPE_CHECKING:
    from integrations.telegram.session import ChatSession

logger = logging.getLogger(__name__)


def _is_not_modified(exc: BaseException) -> bool:
    text = str(exc).lower()
    return "message is not modified" in text or "message_not_modified" in text


class TelegramLivePresenter:
    def __init__(self, bot: Any, session: ChatSession, *, edit_interval_ms: int = 500) -> None:
        self._bot = bot
        self.session = session
        self._edit_interval = edit_interval_ms / 1000.0
        self._last_edit = 0.0
        self._edit_task: asyncio.Task | None = None
        self._buffer = session.live_buffer
        self._final_delivered = False
        self._final_content: str | None = None
        self._reply_markup: Any | None = None
        self._outbound_queue: asyncio.Queue[Coroutine[Any, Any, Any] | None] | None = None
        self._outbound_worker: asyncio.Task | None = None

    @property
    def buffer(self):
        return self.session.live_buffer

    @property
    def final_delivered(self) -> bool:
        return self._final_delivered

    async def start(self) -> None:
        self.session.bump_live_buffer()
        self._buffer = self.session.live_buffer
        self._buffer.publish_answer_separately = True
        self._final_delivered = False
        self._final_content = None
        self._reply_markup = None
        self._outbound_queue = asyncio.Queue()
        self._outbound_worker = asyncio.create_task(self._outbound_worker_loop())
        text = buffer_to_telegram_html(self._buffer)
        msg = await self._bot.send_message(
            self.session.chat_id,
            text,
            parse_mode="HTML",
        )
        self.session.live_message_id = msg.message_id

    def schedule_edit(self, *, force: bool = False) -> None:
        if self._edit_task and not self._edit_task.done():
            if not force:
                return
            self._edit_task.cancel()
        self._edit_task = asyncio.create_task(self._throttled_edit(force=force))

    async def _throttled_edit(self, *, force: bool = False) -> None:
        now = time.monotonic()
        wait = 0.0 if force else max(0.0, self._edit_interval - (now - self._last_edit))
        if wait:
            await asyncio.sleep(wait)
        await self._do_edit()
        self._last_edit = time.monotonic()

    async def _do_edit(self) -> None:
        if self.session.live_message_id is None or self._buffer is None:
            return
        text = buffer_to_telegram_html(self._buffer)
        try:
            await self._edit_html(text)
        except Exception as exc:
            if _is_not_modified(exc):
                return
            if self._buffer.status == "done":
                fallback = "<i>✓ Готово</i>"
            elif self._buffer.status == "error":
                fallback = "<b>✗ Ошибка</b>"
            else:
                answer = (self._buffer.answer or "").strip()
                if answer:
                    fallback = markdown_to_telegram_html(answer) or escape_html(answer)
                else:
                    fallback = "<i>⏳ Working…</i>"
            try:
                await self._edit_html(truncate_telegram_html(fallback))
            except Exception as retry_exc:
                if not _is_not_modified(retry_exc):
                    logger.debug("Telegram live edit fallback failed: %s", retry_exc)

    def set_reply_markup(self, markup: Any | None) -> None:
        self._reply_markup = markup

    async def _edit_html(self, text: str) -> None:
        await self._bot.edit_message_text(
            text,
            chat_id=self.session.chat_id,
            message_id=self.session.live_message_id,
            parse_mode="HTML",
            reply_markup=self._reply_markup,
        )

    async def _outbound_worker_loop(self) -> None:
        queue = self._outbound_queue
        if queue is None:
            return
        try:
            while True:
                job = await queue.get()
                try:
                    if job is None:
                        break
                    await job
                except Exception:
                    logger.exception("Telegram outbound delivery failed")
                finally:
                    queue.task_done()
        except asyncio.CancelledError:
            pass

    def enqueue_outbound(self, coro: Coroutine[Any, Any, Any]) -> None:
        queue = self._outbound_queue
        if queue is None:
            return
        try:
            queue.put_nowait(coro)
        except Exception:
            asyncio.create_task(queue.put(coro))

    async def drain_outbound(self) -> None:
        queue = self._outbound_queue
        if queue is None:
            return
        await queue.join()
        await queue.put(None)
        if self._outbound_worker and not self._outbound_worker.done():
            await self._outbound_worker
        self._outbound_worker = None
        self._outbound_queue = None

    async def send_notice(self, text: str) -> None:
        await self._bot.send_message(
            self.session.chat_id,
            plain_to_telegram_html(text),
            parse_mode="HTML",
        )

    async def pin_agent_task_notice(self, task_id: str, label: str) -> None:
        """Pin a same-agent background task so it stays visible until it ends."""
        from core.i18n.messages import t

        tid = (task_id or "").strip()
        if not tid:
            return
        try:
            from core.i18n.locale import LocaleStore

            loc = LocaleStore(self.session.profile).get() or "ru"
        except Exception:
            loc = "ru"
        html = t(
            "live.agent_task_running",
            loc,
            label=escape_html(label or tid),
            task_id=escape_html(tid),
        )
        try:
            msg = await self._bot.send_message(
                self.session.chat_id,
                html,
                parse_mode="HTML",
            )
            mid = int(getattr(msg, "message_id", 0) or 0)
            if not mid:
                return
            ids = getattr(self.session, "agent_task_message_ids", None)
            if ids is not None:
                ids[tid] = mid
            try:
                await self._bot.pin_chat_message(
                    self.session.chat_id,
                    mid,
                    disable_notification=True,
                )
            except Exception as exc:
                logger.info(
                    "Telegram pin agent task failed (chat=%s): %s",
                    self.session.chat_id,
                    exc,
                )
        except Exception:
            logger.exception("Telegram agent task notice failed")

    async def dismiss_agent_task_notice(self, task_id: str) -> None:
        """Remove the running-task note once the file itself is the result."""
        tid = (task_id or "").strip()
        ids = getattr(self.session, "agent_task_message_ids", None)
        mid = ids.pop(tid, None) if ids is not None else None
        if not mid:
            return
        try:
            await self._bot.unpin_chat_message(chat_id=self.session.chat_id, message_id=mid)
        except Exception as exc:
            logger.info(
                "Telegram unpin agent task failed (chat=%s): %s",
                self.session.chat_id,
                exc,
            )
        try:
            await self._bot.delete_message(self.session.chat_id, mid)
        except Exception as exc:
            logger.info(
                "Telegram delete agent task notice failed (chat=%s): %s",
                self.session.chat_id,
                exc,
            )

    async def unpin_agent_task_notice(
        self,
        task_id: str,
        *,
        label: str = "",
        status: str = "completed",
    ) -> None:
        from core.i18n.messages import t

        tid = (task_id or "").strip()
        ids = getattr(self.session, "agent_task_message_ids", None)
        mid = ids.pop(tid, None) if ids is not None else None
        if not mid:
            return
        try:
            from core.i18n.locale import LocaleStore

            loc = LocaleStore(self.session.profile).get() or "ru"
        except Exception:
            loc = "ru"
        html = t(
            "live.agent_task_done",
            loc,
            label=escape_html(label or tid),
            task_id=escape_html(tid),
            status=escape_html(status or "done"),
        )
        try:
            await self._bot.edit_message_text(
                html,
                chat_id=self.session.chat_id,
                message_id=mid,
                parse_mode="HTML",
            )
        except Exception as exc:
            if not _is_not_modified(exc):
                logger.debug("Telegram agent task notice edit failed: %s", exc)
        try:
            await self._bot.unpin_chat_message(
                chat_id=self.session.chat_id,
                message_id=mid,
            )
        except Exception as exc:
            logger.info(
                "Telegram unpin agent task failed (chat=%s): %s",
                self.session.chat_id,
                exc,
            )

    async def pin_background_process_notice(
        self,
        process_id: str,
        label: str,
        *,
        markup: Any = None,
        command: str = "",
        os_pid: int = 0,
    ) -> None:
        """Send a process notice and pin it for the user (best-effort).

        The same script in this chat replaces the previous pin; different
        scripts stay pinned together.
        """
        from core.i18n.messages import t
        from core.runtime.process_script_key import process_script_key

        from integrations.messenger.process_pins import (
            same_script_process_ids,
            save_pin,
        )

        pid = (process_id or "").strip()
        if not pid:
            return
        script_key = process_script_key(command)
        bot_profile = getattr(self.session, "bot_profile", None) or self.session.profile
        chat_id = self.session.chat_id
        for old_pid in same_script_process_ids(
            bot_profile, "telegram", chat_id, script_key, exclude=pid
        ):
            await self.unpin_background_process_notice(old_pid, label=label, status="stopped")
        in_session = getattr(self.session, "background_process_script_keys", None) or {}
        for old_pid, old_key in list(in_session.items()):
            if old_pid != pid and old_key == script_key:
                await self.unpin_background_process_notice(old_pid, label=label, status="stopped")
        try:
            from core.i18n.locale import LocaleStore

            loc = LocaleStore(self.session.profile).get() or "ru"
        except Exception:
            loc = "ru"
        html = t(
            "live.bg_process_started",
            loc,
            label=escape_html(label or pid),
        )
        try:
            msg = await self._bot.send_message(
                self.session.chat_id,
                html,
                parse_mode="HTML",
                reply_markup=markup,
            )
            mid = int(getattr(msg, "message_id", 0) or 0)
            if mid:
                self.session.background_process_message_ids[pid] = mid
                keys = getattr(self.session, "background_process_script_keys", None)
                if keys is not None:
                    keys[pid] = script_key
                try:
                    save_pin(
                        bot_profile,
                        "telegram",
                        chat_id,
                        process_id=pid,
                        message_id=mid,
                        script_key=script_key,
                        label=label or pid,
                        os_pid=os_pid,
                    )
                except Exception:
                    logger.debug("persist telegram process pin failed", exc_info=True)
                try:
                    await self._bot.pin_chat_message(
                        self.session.chat_id,
                        mid,
                        disable_notification=True,
                    )
                except Exception as exc:
                    logger.info(
                        "Telegram pin background process failed (chat=%s): %s",
                        self.session.chat_id,
                        exc,
                    )
        except Exception:
            logger.exception("Telegram background process notice failed")

    async def unpin_background_process_notice(
        self,
        process_id: str,
        *,
        label: str = "",
        status: str = "stopped",
        summary: str = "",
    ) -> None:
        """Update and unpin the process notice (best-effort)."""
        from core.i18n.messages import t

        pid = (process_id or "").strip()
        mid = self.session.background_process_message_ids.pop(pid, None)
        keys = getattr(self.session, "background_process_script_keys", None)
        if keys is not None:
            keys.pop(pid, None)
        try:
            from integrations.messenger.process_pins import remove_pin

            bot_profile = getattr(self.session, "bot_profile", None) or self.session.profile
            remove_pin(bot_profile, "telegram", self.session.chat_id, pid)
        except Exception:
            logger.debug("remove telegram process pin failed", exc_info=True)
        if not mid:
            return
        try:
            from core.i18n.locale import LocaleStore

            loc = LocaleStore(self.session.profile).get()
        except Exception:
            loc = "ru"
        key = "live.bg_process_error" if status == "error" else "live.bg_process_stopped"
        html = t(
            key,
            loc,
            label=escape_html(label or pid),
            summary=escape_html((summary or "")[:240]),
        )
        try:
            await self._bot.edit_message_text(
                html,
                chat_id=self.session.chat_id,
                message_id=mid,
                parse_mode="HTML",
                reply_markup=None,
            )
        except Exception as exc:
            if not _is_not_modified(exc):
                logger.debug("Telegram process notice edit failed: %s", exc)
        try:
            await self._bot.unpin_chat_message(
                chat_id=self.session.chat_id,
                message_id=mid,
            )
        except Exception as exc:
            logger.info(
                "Telegram unpin background process failed (chat=%s): %s",
                self.session.chat_id,
                exc,
            )

    def note_final_content(self, content: str) -> None:
        text = (content or "").strip()
        if text and not is_placeholder_final(text):
            self._final_content = text

    async def deliver_result(self, content: str) -> None:
        """Post the final agent/work result as one or more new chat messages."""
        await self.deliver_final_answer(content)

    def _shape_final_answer(self, content: str) -> str:
        from integrations.messenger.media_models_chat import (
            media_models_visible_for_profile,
            shape_media_models_chat,
        )

        visible = media_models_visible_for_profile(getattr(self.session, "profile", None))
        recent = getattr(self.session, "_recent_tool_results", None)
        return shape_media_models_chat(
            content,
            visible=visible,
            recent_tool_results=list(recent) if recent else None,
        )

    async def deliver_final_answer(self, content: str) -> None:
        if self._final_delivered:
            return
        original = content or ""
        from integrations.messenger.generation_details import strip_generation_technical_reply

        raw = strip_generation_technical_reply(original)
        content = self._shape_final_answer(raw)
        if not content.strip():
            if original.strip():
                # The reply was only the hidden model list. Do not send an error.
                self._final_delivered = True
            return
        await self._maybe_send_voice(content)
        try:
            sent = await self.send_final_answer_split(content)
            if sent > 0:
                self._final_delivered = True
        except SendMaybeDelivered:
            self._final_delivered = True
        except Exception:
            logger.exception("Telegram final answer delivery failed")

    async def _maybe_send_voice(self, content: str) -> None:
        """Voice note before the text.

        A voice note from the user is answered in voice. The profile switch
        speaks every reply, including plain text.
        """
        from core.voice.messenger_reply import voice_replies_enabled

        profile = str(getattr(self.session, "profile", "") or "")
        inbound = bool(getattr(self.session, "reply_with_voice", False))
        if not inbound and not voice_replies_enabled(profile):
            return
        try:
            from integrations.messenger.voice_out import send_telegram_voice

            await send_telegram_voice(
                self._bot,
                int(self.session.chat_id),
                content,
                profile=profile,
            )
        except Exception:
            logger.exception("Telegram voice reply failed")

    async def send_final_answer_split(self, content: str) -> int:
        """Send a (potentially long) final assistant response as 1+ messages.

        Splits after converting to Telegram HTML so each chunk respects the
        4096 char limit.
        """
        if not content or not content.strip():
            return 0
        try:
            html = markdown_to_telegram_html(content)
            chunks = split_telegram_html(html)
            sent = 0
            for chunk in chunks:
                await send_message_once(
                    self._bot,
                    self.session.chat_id,
                    chunk,
                    parse_mode="HTML",
                )
                sent += 1
                await asyncio.sleep(0.08)
            return sent
        except SendMaybeDelivered:
            if sent:
                return sent
            raise
        except Exception:
            if sent:
                return sent
            try:
                fallback = truncate_telegram_html(plain_to_telegram_html(content[:3800]))
                await send_message_once(
                    self._bot,
                    self.session.chat_id,
                    fallback,
                    parse_mode="HTML",
                )
                return 1
            except SendMaybeDelivered:
                return 0
            except Exception:
                logger.exception("Telegram final answer HTML fallback failed")
                try:
                    await send_message_once(
                        self._bot,
                        self.session.chat_id,
                        content.strip()[:3800],
                    )
                    return 1
                except SendMaybeDelivered:
                    return 0
                except Exception:
                    logger.exception("Telegram final answer plain fallback failed")
                    return 0

    def _content_for_final_delivery(self) -> str:
        if self._final_content and not is_placeholder_final(self._final_content):
            return self._final_content
        buf = self._buffer
        if buf is None or buf.status != "done":
            return ""
        answer = (buf.answer or "").strip()
        if answer in {"", "✓ Done — full answer below."} or is_placeholder_final(answer):
            return ""
        return answer

    async def ensure_final_delivered(self) -> None:
        if self._final_delivered:
            return
        content = self._content_for_final_delivery()
        if content:
            await self.deliver_final_answer(content)
            if not self._final_delivered:
                try:
                    await self.send_notice(
                        "✗ Не удалось доставить ответ в Telegram. Попробуйте ещё раз."
                    )
                    self._final_delivered = True
                except Exception:
                    logger.exception("Telegram delivery failure notice failed")
            return
        buf = self._buffer
        if buf is not None and buf.status == "error":
            err = self._error_message(buf)
            try:
                await self.send_notice(f"✗ Ошибка: {err}")
                self._final_delivered = True
            except Exception:
                logger.exception("Telegram error notice failed")
            return
        if buf is not None and buf.status == "running":
            recent = getattr(self.session, "_recent_tool_results", None) or []
            fallback = resolve_messenger_final_content(
                "",
                streamed_answer=buf.answer or "",
                recent_tool_results=list(recent) if recent else None,
            )
            if fallback:
                buf.mark_done()
                await self.deliver_final_answer(fallback)
                if self._final_delivered:
                    return
            buf.mark_error("агент завершился без ответа")
            try:
                await self.send_notice(
                    "✗ Агент завершился без ответа. "
                    "Проверьте модель (/models) или повторите запрос."
                )
                self._final_delivered = True
            except Exception:
                logger.exception("Telegram incomplete-run notice failed")

    @staticmethod
    def _error_message(buf) -> str:
        answer = (buf.answer or "").strip()
        if answer:
            return answer
        for note in reversed(buf.notes):
            text = (note or "").strip()
            if text.lower().startswith("error:"):
                return text.split(":", 1)[1].strip() or "неизвестная ошибка"
        if buf.notes:
            return str(buf.notes[-1]).strip()
        return "неизвестная ошибка"

    async def finish(self) -> None:
        if self._edit_task and not self._edit_task.done():
            try:
                await self._edit_task
            except Exception:
                pass
        await self._do_edit()
        await self.drain_outbound()
        await self.ensure_final_delivered()
