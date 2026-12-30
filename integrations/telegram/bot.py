"""Aiogram bot wiring for Holix."""

from __future__ import annotations

import asyncio
from typing import Any

from integrations.telegram.approvals import TelegramApprovals
from integrations.telegram.commands import (
    command_specs,
    enable_chat_menu,
    hide_chat_menu,
    register_bot_commands,
)
from integrations.telegram.config import TelegramSettings, load_telegram_settings
from integrations.telegram.host import TelegramHost
from integrations.telegram.inbound import InboundFileGate, compose_telegram_inbound_text
from integrations.telegram.interactive import dispatch_callback
from integrations.telegram.media_group import MediaGroupBuffer, PendingAttachment
from integrations.telegram.session import ChatSession
from integrations.telegram.user_profiles import resolve_user_profile


def _seed_admin_profile_background() -> None:
    try:
        from core.profile_admin_seed import ensure_admin_profile_from_default

        ensure_admin_profile_from_default()
    except Exception:
        pass


class HolixTelegramBot:
    def __init__(
        self, settings: TelegramSettings | None = None, *, profile: str = "default"
    ) -> None:
        self.settings = settings or load_telegram_settings(profile)
        self._sessions: dict[int, ChatSession] = {}
        self._dp: Any = None
        self._bot: Any = None
        from config import settings as app_settings

        delay = max(200, int(app_settings.telegram_media_group_delay_ms or 800)) / 1000.0
        self._media_groups = MediaGroupBuffer(delay_sec=delay)
        self._file_gate = InboundFileGate()
        self._menu_enabled_chats: set[int] = set()

    def _plugin_api_active(self) -> Any:
        from integrations.telegram.plugin_api import get_active_telegram_plugin_api

        return getattr(self, "_plugin_api", None) or get_active_telegram_plugin_api()

    def _allowed(self, user_id: int) -> bool:
        """Check access with hot reload so CLI approve works without bot restart."""
        from integrations.telegram.plugin_api import extension_access_allows

        uid = int(user_id)
        ext_verdict = extension_access_allows(self._plugin_api_active(), uid)
        if ext_verdict is False:
            return False
        if ext_verdict is True:
            return True
        if self.settings.allow_all:
            return True
        from integrations.telegram.allowlist import load_allowed_user_ids

        if uid in load_allowed_user_ids(self.settings.profile):
            return True
        return resolve_user_profile(self.settings.profile, uid) is not None

    async def _run_plugin_gates(
        self,
        message: Any,
        *,
        text: str,
        is_command: bool = False,
        plugin_api: Any | None = None,
        session: Any | None = None,
        host: Any | None = None,
    ) -> bool:
        """Run extension message gates *before* agent/session init.

        Returns False if a gate blocked the message (reply already sent).
        Extensions (e.g. studio_telegram onboarding) own UX for unknown users.
        """
        from integrations.telegram.plugin_api import run_message_gates

        if message is None or getattr(message, "from_user", None) is None:
            return False
        api = plugin_api if plugin_api is not None else self._plugin_api_active()
        gate = await run_message_gates(
            api,
            user_id=int(message.from_user.id),
            chat_id=int(message.chat.id),
            text=text,
            message=message,
            session=session,
            host=host,
            is_command=is_command,
        )
        if not gate.allow:
            await self._reply_gate(message, gate)
            return False
        return True

    async def _send_typing(self, bot: Any, chat_id: int) -> None:
        """Best-effort typing indicator — must never abort message handling."""
        try:
            from aiogram.enums import ChatAction

            await bot.send_chat_action(chat_id, action=ChatAction.TYPING)
        except Exception:
            pass

    async def _reply_gate(self, message: Any, gate: Any) -> None:
        """Send gate denial / upsell message to the user."""
        markup = getattr(gate, "reply_markup", None)
        html = getattr(gate, "reply_html", None)
        text = getattr(gate, "reply_text", None)
        try:
            if html:
                await message.answer(html, parse_mode="HTML", reply_markup=markup)
            elif text:
                await message.answer(text, reply_markup=markup)
        except Exception:
            pass

    async def _handle_unauthorized(
        self,
        bot: Any,
        message: Any,
        *,
        is_start: bool = False,
    ) -> None:
        from integrations.telegram.access_requests import register_access_request

        user = message.from_user
        if user is None:
            await message.answer("Access denied.")
            return

        if not self.settings.access_requests:
            await message.answer("Access denied.")
            return

        req, created = register_access_request(
            self.settings.profile,
            user_id=int(user.id),
            username=getattr(user, "username", None),
            first_name=getattr(user, "first_name", None),
            last_name=getattr(user, "last_name", None),
        )
        if is_start:
            if created:
                text = (
                    "👋 <b>Запрос на доступ отправлен</b>\n\n"
                    f"Ваш Telegram ID: <code>{user.id}</code>\n\n"
                    "Администратор получит уведомление в Telegram.\n"
                    "Ожидайте одобрения доступа."
                )
            else:
                text = (
                    "⏳ <b>Ожидание одобрения</b>\n\n"
                    f"Ваш запрос уже в очереди (ID: <code>{user.id}</code>).\n"
                    "Администратор получит уведомление после проверки."
                )
        else:
            text = (
                "⏳ <b>Доступ ещё не одобрен</b>\n\n"
                f"Ваш Telegram ID: <code>{user.id}</code>.\n"
                "Отправьте /start, если вы ещё не подавали запрос."
            )
        await message.answer(text, parse_mode="HTML")
        if not self.settings.allow_all:
            await hide_chat_menu(bot, message.chat.id)
            self._menu_enabled_chats.discard(message.chat.id)
        if created:
            asyncio.create_task(
                self._notify_admin_new_request(req),
                name=f"tg-admin-notify-{req.user_id}",
            )

    async def _notify_admin_new_request(self, req: Any) -> None:
        try:
            from integrations.telegram.notify import notify_admin_access_request

            await notify_admin_access_request(self.settings.profile, req)
        except Exception:
            pass

    async def _ensure_authorized_menu(
        self,
        bot: Any,
        chat_id: int,
        user_id: int,
        *,
        blocking: bool = True,
    ) -> None:
        if self.settings.allow_all or chat_id in self._menu_enabled_chats:
            return
        import asyncio
        import logging

        from integrations.messenger.locale import messenger_locale

        locale = messenger_locale(self.settings.profile)

        async def _setup() -> None:
            try:
                await enable_chat_menu(
                    bot,
                    chat_id,
                    locale=locale,
                    bot_profile=self.settings.profile,
                    user_id=user_id,
                )
            except Exception as exc:
                logging.getLogger(__name__).warning(
                    "Telegram menu setup failed for chat %s (continuing): %s",
                    chat_id,
                    exc,
                )

        # Mark attempted so a slow/failed menu API does not block every message.
        self._menu_enabled_chats.add(chat_id)
        if blocking:
            await _setup()
        else:
            asyncio.create_task(_setup(), name=f"tg-menu-{chat_id}")

    def _default_profile_for_user(self, user_id: int) -> str:
        mapped = resolve_user_profile(self.settings.profile, user_id)
        return mapped or self.settings.profile

    async def _switch_session_profile(
        self,
        session: ChatSession,
        profile: str,
        *,
        bot: Any | None = None,
    ) -> None:
        from integrations.telegram.agent_setup import create_agent
        from integrations.telegram.typing_indicator import TypingIndicator

        previous_profile = session.profile
        session.profile = profile
        session.conversation_id = f"tg_{profile}_{session.chat_id}"

        async def _create() -> None:
            session.agent = await create_agent(
                profile,
                bot_profile=self.settings.profile,
                telegram_user_id=session.user_id,
            )
            if bot is not None:
                from integrations.telegram.background_events import (
                    attach_telegram_background_events,
                )

                attach_telegram_background_events(bot, session)

        if bot is not None:
            async with TypingIndicator(bot, session.chat_id):
                await _create()
        else:
            await _create()
        if previous_profile != profile:
            session.pending_files.clear()
        session.pending_plan_review_id = None
        session.pending_confirmation_message_id = None
        session.pending_plan_message_ids.clear()
        session.approval_callback_tokens.clear()
        session.plan_callback_tokens.clear()
        session._recent_tool_results.clear()
        session._memory_search_query = ""
        session._memory_search_results.clear()

    async def _send_session_error(self, bot: Any, chat_id: int, exc: Exception) -> None:
        from integrations.telegram.markdown import escape_html

        name = type(exc).__name__
        if name == "InvalidTag":
            text = (
                "❌ Не удалось открыть память профиля (ошибка шифрования).\n"
                "Обратитесь к администратору."
            )
        elif name == "ProfileKeyError":
            text = "❌ Профиль защищён ключом доступа. Обратитесь к администратору."
        elif name == "PermissionError":
            text = f"❌ Нет доступа к этому профилю.\n{escape_html(str(exc))}"
        else:
            text = f"❌ Ошибка инициализации агента: {escape_html(str(exc) or name)}"
        try:
            await bot.send_message(chat_id, text, parse_mode="HTML")
        except Exception:
            pass

    async def _get_session(
        self,
        chat_id: int,
        user_id: int,
        *,
        bot: Any | None = None,
    ) -> ChatSession:
        try:
            if chat_id not in self._sessions:
                profile = self._default_profile_for_user(user_id)
                self._sessions[chat_id] = ChatSession(
                    chat_id=chat_id,
                    user_id=user_id,
                    profile=profile,
                    conversation_id=f"tg_{profile}_{chat_id}",
                    bot_profile=self.settings.profile,
                )
                try:
                    from integrations.messenger.process_pins import hydrate_session_pins

                    hydrate_session_pins(
                        self._sessions[chat_id],
                        platform="telegram",
                        chat_id=chat_id,
                        bot_profile=self.settings.profile,
                    )
                except Exception:
                    pass
            session = self._sessions[chat_id]
            if not session.profile_manual_override:
                target = self._default_profile_for_user(user_id)
                if target != session.profile:
                    await self._switch_session_profile(session, target, bot=bot)
            if session.agent is None:
                lock = getattr(session, "_agent_init_lock", None)
                if lock is None:
                    lock = asyncio.Lock()
                    session._agent_init_lock = lock
                async with lock:
                    if session.agent is None:
                        await self._switch_session_profile(session, session.profile, bot=bot)
            return session
        except Exception as exc:
            if bot is not None:
                await self._send_session_error(bot, chat_id, exc)
            raise

    async def _handle_transcribed_audio(
        self,
        bot: Any,
        message: Any,
        *,
        file_id: str,
        suffix: str,
        settings: TelegramSettings,
    ) -> None:
        from config import settings as app_settings
        from integrations.telegram.markdown import escape_html
        from integrations.telegram.voice_handler import (
            format_transcription_preview,
            process_voice_message,
        )

        if not app_settings.telegram_voice_enabled:
            await message.answer(
                "🎙️ Распознавание голоса отключено. "
                "Установите HOLIX_TELEGRAM_VOICE_ENABLED=true в .env.",
            )
            return

        # Caller already ran extension gates + allowlist (_admit_or_onboard)

        await self._send_typing(bot, message.chat.id)

        session = await self._get_session(message.chat.id, message.from_user.id, bot=bot)
        try:
            transcribed = await process_voice_message(
                bot,
                file_id,
                suffix=suffix,
                profile=session.profile,
            )
        except RuntimeError as exc:
            await message.answer(
                f"🎙️ <b>Голосовое сообщение</b>\n\n"
                f"❌ Не удалось распознать: {escape_html(str(exc))}",
                parse_mode="HTML",
            )
            return
        except Exception as exc:
            await message.answer(
                f"🎙️ <b>Голосовое сообщение</b>\n\n❌ Ошибка распознавания: {escape_html(str(exc))}",
                parse_mode="HTML",
            )
            return

        if not transcribed:
            await message.answer(
                "🎙️ <b>Голосовое сообщение</b>\n\n"
                "❌ Не удалось распознать речь. Попробуйте ещё раз.",
                parse_mode="HTML",
            )
            return

        preview = format_transcription_preview(transcribed)
        await message.answer(
            f"🎙️ <b>Распознано:</b>\n\n<i>{preview}</i>",
            parse_mode="HTML",
        )

        from integrations.messenger.forwards import combine_forward_text
        from integrations.messenger.locale import messenger_locale
        from integrations.telegram.forwards import (
            is_telegram_forward,
            telegram_forward_origin_label,
        )

        if is_telegram_forward(message):
            transcribed = combine_forward_text(
                forwarded=transcribed,
                origin=telegram_forward_origin_label(message),
                locale=messenger_locale(session.profile),
                has_media=True,
            )

        host = TelegramHost(bot, session, edit_interval_ms=settings.edit_interval_ms)
        await host.handle_user_text(transcribed, reply_with_voice=True)

    async def _pass_message_gate(
        self,
        message: Any,
        *,
        user_id: int,
        chat_id: int,
        text: str,
        session: Any = None,
        host: Any = None,
        is_command: bool = False,
    ) -> bool:
        """Return False if a plugin gate blocked the message (reply already sent)."""
        from integrations.telegram.plugin_api import (
            get_active_telegram_plugin_api,
        )

        api = getattr(self, "_plugin_api", None) or get_active_telegram_plugin_api()
        return await self._run_plugin_gates(
            message,
            text=text,
            is_command=is_command,
            plugin_api=api,
            session=session,
            host=host,
        )

    async def _enqueue_file_attachment(
        self,
        bot: Any,
        message: Any,
        *,
        attachment: PendingAttachment,
        settings: TelegramSettings,
        caption: str | None = None,
        process_now: bool = False,
    ) -> None:
        from config import settings as app_settings

        if not app_settings.telegram_files_enabled:
            await message.answer(
                "📎 Приём файлов отключён. Установите HOLIX_TELEGRAM_FILES_ENABLED=true.",
            )
            return

        caption_text = (
            caption if caption is not None else (getattr(message, "caption", None) or "")
        ).strip()
        media_group_id = getattr(message, "media_group_id", None)
        chat_id = message.chat.id

        if not media_group_id:
            self._file_gate.begin(chat_id)
            try:
                await self._finalize_attachments(
                    bot,
                    chat_id=chat_id,
                    user_id=message.from_user.id,
                    items=[attachment],
                    caption=caption_text,
                    settings=settings,
                    process_now=process_now,
                )
            finally:
                self._file_gate.end(chat_id)
            return

        self._file_gate.begin(chat_id)

        async def _flush(batch) -> None:
            try:
                await self._finalize_attachments(
                    bot,
                    chat_id=batch.chat_id,
                    user_id=batch.user_id,
                    items=list(batch.items),
                    caption=batch.caption,
                    settings=settings,
                    process_now=batch.process_now,
                )
            finally:
                for _ in batch.items:
                    self._file_gate.end(batch.chat_id)

        try:
            await self._media_groups.add(
                chat_id=chat_id,
                user_id=message.from_user.id,
                media_group_id=str(media_group_id),
                item=attachment,
                caption=caption_text,
                on_flush=_flush,
                process_now=process_now,
            )
        except Exception:
            self._file_gate.end(chat_id)
            raise

    async def _finalize_attachments(
        self,
        bot: Any,
        *,
        chat_id: int,
        user_id: int,
        items: list[PendingAttachment],
        caption: str,
        settings: TelegramSettings,
        process_now: bool = False,
    ) -> None:
        from integrations.telegram.file_handler import (
            SavedTelegramFile,
            build_agent_prompt,
            format_files_preview,
            save_telegram_attachment,
        )
        from integrations.telegram.markdown import escape_html

        await self._send_typing(bot, chat_id)

        session = await self._get_session(chat_id, user_id, bot=bot)
        saved_files: list[SavedTelegramFile] = []
        errors: list[str] = []

        for item in items:
            try:
                saved = await save_telegram_attachment(
                    bot,
                    item.file_id,
                    profile=session.profile,
                    chat_id=chat_id,
                    file_name=item.file_name,
                    mime_type=item.mime_type,
                    file_size=item.file_size,
                    bot_profile=session.bot_profile,
                    telegram_user_id=session.user_id,
                    conversation_id=session.conversation_id,
                )
                saved_files.append(saved)
            except Exception as exc:
                import logging

                logging.getLogger(__name__).exception(
                    "Telegram attachment save failed for profile=%s file=%s",
                    session.profile,
                    item.file_name,
                )
                errors.append(f"{item.file_name}: {exc}")

        if not saved_files and errors:
            await bot.send_message(
                chat_id,
                f"📎 <b>Файлы</b>\n\n❌ {escape_html('; '.join(errors))}",
                parse_mode="HTML",
            )
            return

        host = TelegramHost(bot, session, edit_interval_ms=settings.edit_interval_ms)
        preview = format_files_preview(saved_files, errors=errors)

        if caption or process_now:
            await bot.send_message(chat_id, preview, parse_mode="HTML")
            prompt = build_agent_prompt(caption, saved_files)

            class _GateMsg:
                async def answer(self, text: str, **kwargs: Any) -> None:
                    await bot.send_message(chat_id, text, **kwargs)

            if not await self._pass_message_gate(
                _GateMsg(),
                user_id=session.user_id,
                chat_id=chat_id,
                text=prompt,
                session=session,
                host=host,
                is_command=False,
            ):
                return
            await host.handle_user_text(prompt)
            return

        session.pending_files.extend(saved_files)
        count = len(saved_files)
        await bot.send_message(
            chat_id,
            preview + f"\n\nСохранено файлов: {count}. Напишите задачу "
            "(можно добавить ещё файлы, затем одно сообщение с инструкцией).",
            parse_mode="HTML",
        )

    async def _flush_pending_files(
        self,
        bot: Any,
        message: Any,
        *,
        user_text: str,
        settings: TelegramSettings,
    ) -> bool:
        return await self._deliver_user_turn(
            bot,
            message,
            user_text=user_text,
            settings=settings,
        )

    async def _save_reply_attachments(
        self,
        bot: Any,
        *,
        reply: Any,
        session: ChatSession,
        chat_id: int,
    ) -> list[Any]:
        from integrations.telegram.file_handler import save_telegram_attachment
        from integrations.telegram.forwards import pending_attachment_from_message

        attachment = pending_attachment_from_message(reply)
        if attachment is None:
            return []
        try:
            saved = await save_telegram_attachment(
                bot,
                attachment.file_id,
                profile=session.profile,
                chat_id=chat_id,
                file_name=attachment.file_name,
                mime_type=attachment.mime_type,
                file_size=attachment.file_size,
                bot_profile=session.bot_profile,
                telegram_user_id=session.user_id,
                conversation_id=session.conversation_id,
            )
            return [saved]
        except Exception:
            import logging

            logging.getLogger(__name__).exception(
                "Telegram reply attachment save failed for profile=%s file=%s",
                session.profile,
                attachment.file_name,
            )
            return []

    async def _deliver_user_turn(
        self,
        bot: Any,
        message: Any,
        *,
        user_text: str,
        settings: TelegramSettings | None = None,
    ) -> bool:
        """Wait for in-flight file saves, attach reply media, then run the agent."""
        _ = settings
        await self._file_gate.wait_idle(message.chat.id)
        session = await self._get_session(message.chat.id, message.from_user.id, bot=bot)
        from integrations.telegram.file_handler import build_agent_prompt

        files = list(session.pending_files)
        session.pending_files.clear()
        reply = getattr(message, "reply_to_message", None)
        if reply is not None:
            files.extend(
                await self._save_reply_attachments(
                    bot,
                    reply=reply,
                    session=session,
                    chat_id=message.chat.id,
                )
            )
        host = TelegramHost(bot, session, edit_interval_ms=settings.edit_interval_ms)
        reply_id = getattr(reply, "message_id", None) if reply is not None else None
        if files:
            await host.handle_user_text(
                build_agent_prompt(user_text, files),
                reply_to_message_id=reply_id,
            )
            return True
        if user_text.strip():
            await host.handle_user_text(user_text, reply_to_message_id=reply_id)
            return True
        return False

    def build(self) -> tuple[Any, Any]:
        try:
            from aiogram import Bot, Dispatcher, F
            from aiogram.filters import Command, CommandStart
            from aiogram.types import CallbackQuery, Message
        except ImportError as e:
            raise ImportError("Telegram support requires aiogram: uv sync --extra telegram") from e

        from integrations.telegram.api_session import telegram_bot_session
        from integrations.telegram.voice_handler import suffix_for_audio

        bot = Bot(token=self.settings.bot_token, session=telegram_bot_session())
        dp = Dispatcher()
        settings = self.settings

        # --- Telegram plugins (billing, CRM, …) — no product logic in Holix core ---
        from integrations.telegram.plugin_api import (
            TelegramPluginAPI,
            apply_telegram_handlers,
            load_telegram_plugins,
        )

        plugin_api = TelegramPluginAPI(
            bot_profile=settings.profile,
            settings=settings,
            bot=bot,
            dispatcher=dp,
            get_session=self._get_session,
            make_host=lambda b, s: TelegramHost(b, s, edit_interval_ms=settings.edit_interval_ms),
        )
        load_telegram_plugins(plugin_api)
        self._plugin_api = plugin_api

        # Core commands only in Command() filter; extension cmds use own handlers.
        menu_commands = [spec.command for spec in command_specs()]

        # Extension handlers first so /pay etc. are not swallowed by free-text.
        apply_telegram_handlers(plugin_api)

        @dp.startup()
        async def _on_startup() -> None:
            import asyncio

            from integrations.messenger.locale import (
                bootstrap_messenger_locales,
                messenger_locale,
            )
            from integrations.messenger.platforms import TELEGRAM_PLATFORM

            asyncio.create_task(
                asyncio.to_thread(_seed_admin_profile_background),
                name="tg-admin-profile-seed",
            )
            asyncio.create_task(
                asyncio.to_thread(
                    bootstrap_messenger_locales,
                    TELEGRAM_PLATFORM,
                    settings.profile,
                ),
                name="tg-locale-bootstrap",
            )
            locale = messenger_locale(settings.profile)
            registered = await register_bot_commands(
                bot,
                locale=locale,
                bot_profile=settings.profile,
            )
            if registered:
                print(f"Telegram menu: {len(registered)} commands", flush=True)
            elif not settings.allow_all:
                # Per-chat menus are registered lazily on first authorized message.
                print(
                    "Telegram menu: per-chat (registered on first authorized message)",
                    flush=True,
                )
            from integrations.telegram.voice_handler import warm_local_whisper_model_async

            asyncio.create_task(
                warm_local_whisper_model_async(profile=settings.profile),
                name="whisper-model-download",
            )

        @dp.message(CommandStart())
        async def cmd_start(message: Message) -> None:
            if message.from_user is None:
                return
            # Extension onboarding (studio_telegram) before allowlist / agent init
            if not await self._run_plugin_gates(
                message,
                text=(message.text or "/start"),
                is_command=True,
                plugin_api=plugin_api,
            ):
                return
            if not self._allowed(message.from_user.id):
                await self._handle_unauthorized(bot, message, is_start=True)
                return
            await self._ensure_authorized_menu(bot, message.chat.id, message.from_user.id)
            from core.host.help_guide import render_help_page

            from integrations.messenger.locale import messenger_locale
            from integrations.telegram.keyboards import help_guide_keyboard

            loc = messenger_locale(settings.profile)
            html, rows = render_help_page("home", loc, html=True)
            await message.answer(
                html,
                parse_mode="HTML",
                reply_markup=help_guide_keyboard(rows),
            )

        @dp.message(Command(*menu_commands))
        async def on_menu_command(message: Message) -> None:
            if message.from_user is None or not message.text:
                return
            text = message.text.strip()
            # Gates first — unknown users never hit create_agent / PermissionError
            if not await self._run_plugin_gates(
                message,
                text=text,
                is_command=True,
                plugin_api=plugin_api,
            ):
                return
            if not self._allowed(message.from_user.id):
                await self._handle_unauthorized(bot, message)
                return
            from core.i18n import t

            from integrations.messenger.locale import messenger_locale
            from integrations.telegram.command_access import is_command_allowed
            from integrations.telegram.markdown import escape_html

            cmd_token = text.split()[0].lstrip("/").lower()
            if not is_command_allowed(cmd_token, settings.profile, message.from_user.id):
                lang = messenger_locale(settings.profile)
                await message.answer(
                    escape_html(t("tg.menu_unavailable", lang)),
                    parse_mode="HTML",
                )
                return
            await self._ensure_authorized_menu(bot, message.chat.id, message.from_user.id)
            session = await self._get_session(message.chat.id, message.from_user.id, bot=bot)
            host = TelegramHost(bot, session, edit_interval_ms=settings.edit_interval_ms)
            await host.handle_user_text(text)

        @dp.message(F.text)
        async def on_text(message: Message) -> None:
            if message.from_user is None or message.text is None:
                return
            # 1) Extension gates (Studio pitch / invite) — no agent session yet
            if not await self._run_plugin_gates(
                message,
                text=message.text,
                is_command=False,
                plugin_api=plugin_api,
            ):
                return
            # 2) Core allowlist (after extensions had a chance to own UX)
            if not self._allowed(message.from_user.id):
                await self._handle_unauthorized(bot, message)
                return
            await self._send_typing(bot, message.chat.id)
            await self._ensure_authorized_menu(
                bot,
                message.chat.id,
                message.from_user.id,
                blocking=False,
            )
            if message.text.strip().lower().startswith("/advice"):
                try:
                    session = await self._get_session(
                        message.chat.id, message.from_user.id, bot=bot
                    )
                except Exception:
                    return
                from core.attention.deliver import try_advice_command

                note = await try_advice_command(
                    session.profile,
                    message.text,
                    agent=getattr(session, "agent", None),
                )
                if note:
                    await message.answer(note)
                return
            if message.text.strip().startswith("/"):
                return
            try:
                session = await self._get_session(message.chat.id, message.from_user.id, bot=bot)
            except Exception:
                return
            from integrations.messenger.locale import messenger_locale
            from integrations.telegram.forwards import (
                compose_telegram_forward_prompt,
                is_telegram_forward,
            )

            locale = messenger_locale(session.profile)
            user_text = message.text
            if is_telegram_forward(message):
                user_text = compose_telegram_forward_prompt(
                    message,
                    locale=locale,
                    has_media=False,
                )
            user_text = compose_telegram_inbound_text(
                message,
                user_text=user_text,
                locale=locale,
            )
            try:
                await self._deliver_user_turn(
                    bot,
                    message,
                    user_text=user_text,
                    settings=settings,
                )
            except Exception as exc:
                print(
                    f"Telegram on_text failed (chat={message.chat.id}): "
                    f"{type(exc).__name__}: {exc}",
                    flush=True,
                )
                try:
                    await message.answer("⚠️ Не удалось обработать сообщение. Попробуйте ещё раз.")
                except Exception:
                    pass

        async def _admit_or_onboard(message: Message, *, text: str) -> bool:
            """Extension gate → allowlist. False means stop (reply already sent)."""
            if not await self._run_plugin_gates(
                message,
                text=text,
                is_command=False,
                plugin_api=plugin_api,
            ):
                return False
            if not self._allowed(message.from_user.id):
                await self._handle_unauthorized(bot, message)
                return False
            return True

        @dp.message(F.voice)
        async def on_voice(message: Message) -> None:
            """Handle voice notes: download → Whisper → process as text."""
            if message.from_user is None or message.voice is None:
                return
            if not await _admit_or_onboard(message, text="[voice]"):
                return
            await self._handle_transcribed_audio(
                bot,
                message,
                file_id=message.voice.file_id,
                suffix=".ogg",
                settings=settings,
            )

        @dp.message(F.audio)
        async def on_audio(message: Message) -> None:
            """Handle audio attachments (mp3/m4a) the same way as voice notes."""
            if message.from_user is None or message.audio is None:
                return
            if not await _admit_or_onboard(message, text="[audio]"):
                return
            suffix = suffix_for_audio(mime_type=message.audio.mime_type)
            await self._handle_transcribed_audio(
                bot,
                message,
                file_id=message.audio.file_id,
                suffix=suffix,
                settings=settings,
            )

        @dp.message(F.photo | F.document | F.video | F.animation | F.video_note)
        async def on_media(message: Message) -> None:
            from integrations.messenger.locale import messenger_locale
            from integrations.telegram.forwards import (
                compose_telegram_forward_prompt,
                is_telegram_forward,
                pending_attachment_from_message,
            )

            if message.from_user is None:
                return
            attachment = pending_attachment_from_message(message)
            if attachment is None:
                return
            if not await _admit_or_onboard(message, text="[media]"):
                return

            forwarded = is_telegram_forward(message)
            caption = (getattr(message, "caption", None) or "").strip()
            if forwarded:
                try:
                    session = await self._get_session(
                        message.chat.id, message.from_user.id, bot=bot
                    )
                    locale = messenger_locale(session.profile)
                except Exception:
                    locale = "ru"
                caption = compose_telegram_forward_prompt(message, locale=locale, has_media=True)
            await self._enqueue_file_attachment(
                bot,
                message,
                attachment=attachment,
                settings=settings,
                caption=caption,
                process_now=forwarded,
            )

        @dp.callback_query(F.data.startswith("mg:"))
        async def on_media_details(query: CallbackQuery) -> None:
            if query.from_user is None or not query.data:
                return
            if not self._allowed(query.from_user.id):
                await query.answer("Access pending approval.", show_alert=True)
                return
            from integrations.messenger.generation_details import lookup_generation_details

            text = lookup_generation_details(query.data.split(":", 1)[1])
            if not text:
                await query.answer("Нет данных", show_alert=True)
                return
            await query.answer()
            if query.message is not None:
                await query.message.answer(text[:4000])

        @dp.callback_query(F.data.startswith("sk:"))
        async def on_skill_cb(query: CallbackQuery) -> None:
            if query.from_user is None or not query.data:
                return
            if not self._allowed(query.from_user.id):
                await query.answer("Access pending approval.", show_alert=True)
                return
            parts = query.data.split(":")
            if len(parts) != 3 or parts[1] not in {"a", "r"}:
                await query.answer("Invalid.", show_alert=True)
                return
            session = await self._get_session(query.message.chat.id, query.from_user.id, bot=bot)
            from core.i18n.locale import LocaleStore
            from core.skills.decisions import decide_skill_proposal

            profile = getattr(session, "profile", None) or self.settings.profile
            loc = LocaleStore(profile).get()
            result = decide_skill_proposal(
                profile,
                parts[2],
                approve=parts[1] == "a",
                locale=loc,
            )
            await query.answer(result.get("message") or "OK", show_alert=not result.get("ok"))

        @dp.callback_query(F.data.startswith("sb:"))
        async def on_step_budget_cb(query: CallbackQuery) -> None:
            if query.from_user is None or not query.data:
                return
            if not self._allowed(query.from_user.id):
                await query.answer("Access pending approval.", show_alert=True)
                return
            parts = query.data.split(":")
            if len(parts) != 3:
                await query.answer("Invalid.", show_alert=True)
                return
            _, rid, code = parts
            session = await self._get_session(query.message.chat.id, query.from_user.id, bot=bot)
            approvals = TelegramApprovals(bot, session)
            if approvals.resolve_step_budget_callback(rid, code):
                await query.answer("OK")
            else:
                await query.answer(
                    "Could not apply. Tap the latest step-limit message.",
                    show_alert=True,
                )

        @dp.callback_query(F.data.startswith("cfm:"))
        async def on_confirm_cb(query: CallbackQuery) -> None:
            if query.from_user is None or not query.data:
                return
            if not self._allowed(query.from_user.id):
                await query.answer("Access pending approval.", show_alert=True)
                return
            parts = query.data.split(":")
            if len(parts) != 3:
                await query.answer("Invalid.", show_alert=True)
                return
            _, cid, code = parts
            session = await self._get_session(query.message.chat.id, query.from_user.id, bot=bot)
            approvals = TelegramApprovals(bot, session)
            if approvals.resolve_confirmation_callback(cid, code):
                await approvals.dismiss_confirmation_ui()
                await query.answer("Applied.")
            else:
                await query.answer(
                    "Could not apply. Tap the latest confirmation message or send /yes.",
                    show_alert=True,
                )

        @dp.callback_query(F.data.startswith("mcp:"))
        async def on_mcp_cb(query: CallbackQuery) -> None:
            if query.from_user is None or not query.data or query.message is None:
                return
            if not self._allowed(query.from_user.id):
                await query.answer("Access denied.", show_alert=True)
                return
            session = await self._get_session(query.message.chat.id, query.from_user.id, bot=bot)
            host = TelegramHost(bot, session, edit_interval_ms=settings.edit_interval_ms)
            value = query.data.split(":", 1)[1] if ":" in query.data else ""
            try:
                from integrations.telegram.interactive import TelegramInteractive

                await TelegramInteractive(host)._handle_mcp_callback(value)
                await query.answer("OK")
            except Exception as exc:
                await query.answer(f"Error: {exc}"[:200], show_alert=True)

        @dp.callback_query(F.data.startswith("hx:ar"))
        async def on_access_admin_cb(query: CallbackQuery) -> None:
            if query.from_user is None or not query.data or query.message is None:
                return
            from integrations.telegram.access_approval import handle_access_admin_callback
            from integrations.telegram.keyboards import parse_callback

            parsed = parse_callback(query.data)
            if not parsed:
                await query.answer("Неверная кнопка.", show_alert=True)
                return
            action, value = parsed
            try:
                msg = await handle_access_admin_callback(
                    self.settings.profile,
                    actor_user_id=int(query.from_user.id),
                    action=action,
                    value=value,
                    message=query.message,
                    bot=bot,
                )
                await query.answer(msg[:200] if msg else "OK")
            except ValueError as exc:
                await query.answer(str(exc)[:200], show_alert=True)
            except Exception as exc:
                await query.answer(f"Ошибка: {exc}"[:200], show_alert=True)

        @dp.callback_query(F.data.startswith("hx:"))
        async def on_holix_ui_cb(query: CallbackQuery) -> None:
            if query.from_user is None or not query.data or query.message is None:
                return
            if query.data.startswith("hx:ar"):
                return
            if not self._allowed(query.from_user.id):
                await query.answer("Access denied.", show_alert=True)
                return
            session = await self._get_session(query.message.chat.id, query.from_user.id, bot=bot)
            host = TelegramHost(bot, session, edit_interval_ms=settings.edit_interval_ms)
            host._ui_message_id = query.message.message_id
            try:
                msg = await dispatch_callback(host, query.data)
                await query.answer(msg[:200] if msg else "OK")
            except Exception as exc:
                await query.answer(f"Error: {exc}"[:200], show_alert=True)

        @dp.callback_query(F.data.startswith("plan:"))
        async def on_plan_cb(query: CallbackQuery) -> None:
            if query.from_user is None or not query.data:
                return
            if not self._allowed(query.from_user.id):
                await query.answer("Access denied.", show_alert=True)
                return
            parts = query.data.split(":")
            if len(parts) != 3:
                await query.answer("Invalid.", show_alert=True)
                return
            _, rid, action = parts
            session = await self._get_session(query.message.chat.id, query.from_user.id, bot=bot)
            approvals = TelegramApprovals(bot, session)
            if approvals.resolve_plan_callback(rid, action):
                await approvals.dismiss_plan_review_ui()
                await query.answer("Plan updated.")
            else:
                await query.answer(
                    "Could not apply. Use the latest plan message or reply in chat.",
                    show_alert=True,
                )

        self._bot = bot
        self._dp = dp
        return bot, dp

    async def _unpin_stored_pin(
        self,
        bot: Any,
        chat_id: str,
        process_id: str,
        rec: dict[str, Any],
    ) -> None:
        session = None
        try:
            session = self._sessions.get(int(chat_id))
        except (TypeError, ValueError):
            session = None
        if session is not None:
            from integrations.telegram.live_presenter import TelegramLivePresenter

            presenter = TelegramLivePresenter(bot, session)
            await presenter.unpin_background_process_notice(
                process_id,
                label=str(rec.get("label") or process_id),
                status="stopped",
            )
            return
        mid = rec.get("message_id")
        if mid:
            try:
                await bot.unpin_chat_message(chat_id=int(chat_id), message_id=int(mid))
            except Exception:
                pass
        from integrations.messenger.process_pins import remove_pin

        remove_pin(self.settings.profile, "telegram", chat_id, process_id)

    async def _unpin_stopped_record(self, bot: Any, rec: Any) -> None:
        process_id = str(getattr(rec, "process_id", "") or "")
        if not process_id:
            return
        chat_id = getattr(rec, "chat_id", None)
        if chat_id:
            await self._unpin_stored_pin(
                bot,
                str(chat_id),
                process_id,
                {"label": getattr(rec, "label", "")},
            )
            return
        from integrations.messenger.process_pins import iter_platform_pins

        for cid, pid, pin in iter_platform_pins(self.settings.profile, "telegram"):
            if pid == process_id:
                await self._unpin_stored_pin(bot, cid, pid, pin)

    async def run_polling(self) -> None:
        from config import settings

        if (
            not self.settings.allow_all
            and not self.settings.allowed_ids()
            and not self.settings.can_start_without_allowlist()
        ):
            if settings.is_production and settings.telegram_require_allowlist_in_production:
                raise RuntimeError(
                    "HOLIX_TELEGRAM_ALLOWED_USERS is required when HOLIX_ENV=production "
                    "(or enable HOLIX_TELEGRAM_ACCESS_REQUESTS=true)"
                )
            raise RuntimeError(
                "HOLIX_TELEGRAM_ALLOWED_USERS is required "
                "(or HOLIX_TELEGRAM_ACCESS_REQUESTS=true / HOLIX_TELEGRAM_ALLOW_ALL=true)"
            )
        if not self.settings.bot_token:
            raise RuntimeError("Set TELEGRAM_BOT_TOKEN in environment or .env")
        bot, dp = self.build()
        from core.runtime.background_process import (
            register_process_stop_hook,
            unregister_process_stop_hook,
        )

        from integrations.messenger.process_pin_watch import watch_dead_pins

        def _on_stopped(rec: Any) -> None:
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return
            loop.create_task(self._unpin_stopped_record(bot, rec), name="tg-unpin-stopped")

        register_process_stop_hook(_on_stopped)
        watch = asyncio.create_task(
            watch_dead_pins(
                bot_profile=self.settings.profile,
                platform="telegram",
                unpin=lambda chat_id, pid, rec: self._unpin_stored_pin(bot, chat_id, pid, rec),
            ),
            name="tg-process-pin-watch",
        )
        try:
            await dp.start_polling(bot)
        finally:
            watch.cancel()
            unregister_process_stop_hook(_on_stopped)
