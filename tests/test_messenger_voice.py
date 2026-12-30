"""Messenger voice replies stay off until the profile asks for them."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from core.voice.messenger_reply import spoken_text, voice_replies_enabled
from core.voice.profile_settings import dialogue_settings, save_dialogue_settings


def test_spoken_text_drops_markup() -> None:
    raw = "Смотри **готово**.\n```\nprint(1)\n```\n[сайт](https://example.com) `код`"
    assert spoken_text(raw) == "Смотри готово. сайт код"


def test_voice_replies_follow_the_profile_and_the_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    monkeypatch.setenv("HOLIX_HOME", str(tmp_path))
    monkeypatch.delenv("HOLIX_MESSENGER_VOICE_REPLIES", raising=False)
    assert dialogue_settings("default")["voice_replies"] is False
    assert voice_replies_enabled("default") is False
    save_dialogue_settings("default", voice_replies=True)
    assert voice_replies_enabled("default") is True
    monkeypatch.setenv("HOLIX_MESSENGER_VOICE_REPLIES", "false")
    assert voice_replies_enabled("default") is False
    monkeypatch.setenv("HOLIX_MESSENGER_VOICE_REPLIES", "true")
    assert voice_replies_enabled("default") is True


@pytest.mark.asyncio
async def test_telegram_speaks_before_the_text_when_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from integrations.telegram.live_presenter import TelegramLivePresenter
    from integrations.telegram.session import ChatSession

    monkeypatch.setattr(
        "core.voice.messenger_reply.voice_replies_enabled",
        lambda profile: True,
    )
    send_voice = AsyncMock()
    monkeypatch.setattr(
        "integrations.messenger.voice_out.send_telegram_voice",
        send_voice,
    )
    bot = MagicMock()
    bot.send_message = AsyncMock(return_value=MagicMock(message_id=9))
    session = ChatSession(chat_id=7, user_id=2, profile="default", conversation_id="tg_default_7")
    presenter = TelegramLivePresenter(bot, session)
    order: list[str] = []
    send_voice.side_effect = lambda *args, **kwargs: order.append("voice")

    async def _text(*args, **kwargs):
        order.append("text")
        return MagicMock(message_id=9)

    bot.send_message.side_effect = _text
    await presenter.deliver_final_answer("Ответ готов")
    assert order == ["voice", "text"]
    assert presenter.final_delivered is True


@pytest.mark.asyncio
async def test_inbound_voice_is_answered_even_when_the_switch_is_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from integrations.telegram.live_presenter import TelegramLivePresenter
    from integrations.telegram.session import ChatSession

    monkeypatch.setattr(
        "core.voice.messenger_reply.voice_replies_enabled",
        lambda profile: False,
    )
    send_voice = AsyncMock()
    monkeypatch.setattr(
        "integrations.messenger.voice_out.send_telegram_voice",
        send_voice,
    )
    bot = MagicMock()
    bot.send_message = AsyncMock(return_value=MagicMock(message_id=9))
    session = ChatSession(chat_id=7, user_id=2, profile="default", conversation_id="tg_default_7")
    session.reply_with_voice = True
    presenter = TelegramLivePresenter(bot, session)
    await presenter.deliver_final_answer("Слышу")
    send_voice.assert_awaited_once()
    bot.send_message.assert_awaited()


@pytest.mark.asyncio
async def test_plain_text_stays_silent_when_the_switch_is_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from integrations.telegram.live_presenter import TelegramLivePresenter
    from integrations.telegram.session import ChatSession

    monkeypatch.setattr(
        "core.voice.messenger_reply.voice_replies_enabled",
        lambda profile: False,
    )
    send_voice = AsyncMock()
    monkeypatch.setattr(
        "integrations.messenger.voice_out.send_telegram_voice",
        send_voice,
    )
    bot = MagicMock()
    bot.send_message = AsyncMock(return_value=MagicMock(message_id=9))
    session = ChatSession(chat_id=7, user_id=2, profile="default", conversation_id="tg_default_7")
    presenter = TelegramLivePresenter(bot, session)
    await presenter.deliver_final_answer("Только текст")
    send_voice.assert_not_awaited()
    bot.send_message.assert_awaited()


def test_only_audio_requires_every_attachment_to_be_audio() -> None:
    from integrations.max.file_handler import PendingMaxAttachment
    from integrations.max.voice_in import only_audio

    clip = PendingMaxAttachment(
        attachment_type="audio",
        url="https://example.invalid/a",
        file_name="audio_1.m4a",
        mime_type="audio/mp4",
    )
    photo = PendingMaxAttachment(
        attachment_type="image",
        url="https://example.invalid/p",
        file_name="photo.jpg",
        mime_type="image/jpeg",
    )
    assert only_audio([clip]) is True
    assert only_audio([clip, photo]) is False
    assert only_audio([]) is False
