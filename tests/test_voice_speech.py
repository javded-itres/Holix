"""Speech text: emojis and symbol runs must not reach the TTS engine."""

from __future__ import annotations

from core.voice.speech import plain_speech, split_for_voice


def test_plain_speech_drops_emojis() -> None:
    spoken = plain_speech("Привет! 😀 Как дела? 🙂 Всё хорошо 👍")
    for emoji in ("😀", "🙂", "👍"):
        assert emoji not in spoken
    assert "Привет!" in spoken
    assert "Как дела?" in spoken


def test_plain_speech_normalizes_ellipsis_and_repeats() -> None:
    spoken = plain_speech("Ну... ладно!!! Правда???")
    assert "..." not in spoken
    assert "…" not in spoken
    assert "!!!" not in spoken
    assert "???" not in spoken
    assert spoken.startswith("Ну.")


def test_plain_speech_drops_dashes_and_rules() -> None:
    spoken = plain_speech("Первое — важно\n---\nВторое – тоже")
    assert "—" not in spoken and "–" not in spoken
    assert "---" not in spoken
    assert "Первое" in spoken and "Второе" in spoken


def test_plain_speech_returns_nothing_for_symbols_only() -> None:
    assert plain_speech("😀🙂🔥 ... !!!") == ""
    assert plain_speech("—") == ""
    assert plain_speech("") == ""


def test_split_for_voice_keeps_emoji_in_chat_but_not_in_speech() -> None:
    display, speech, _rest = split_for_voice("Отлично, всё хорошо 🙂. Идём дальше")
    assert "🙂" in display
    assert "🙂" not in speech
    assert speech.startswith("Отлично")


def test_split_for_voice_keeps_markdown_out_of_speech() -> None:
    display, speech, rest = split_for_voice("**Готово**, всё сделано! ✅")
    assert "**" in display
    assert "**" not in speech
    assert speech.startswith("Готово")
    # Эмодзи после границы предложения остаётся в остатке и в речь не попадёт.
    assert "✅" in rest


def test_plain_speech_replaces_symbols_with_words() -> None:
    spoken = plain_speech("Цена 100 ₽, рост 5% → ×2 №1")
    assert "₽" not in spoken and "%" not in spoken
    assert "рублей" in spoken
    assert "процентов" in spoken
    assert "номер" in spoken
    # После замены не должно остаться пробела перед запятой.
    assert " ," not in spoken


def test_plain_speech_drops_unpronounceable_glyphs() -> None:
    spoken = plain_speech("© ® ™ ∞ {a} [b] <c>")
    for glyph in ("©", "®", "™", "∞", "{", "}", "[", "]", "<", ">"):
        assert glyph not in spoken
    assert "a" in spoken and "b" in spoken and "c" in spoken


def test_plain_speech_reads_celsius_as_words() -> None:
    spoken = plain_speech("На улице 20°C, вода 5°")
    assert "°" not in spoken
    assert "20 градусов Цельсия" in spoken
    assert "5 градусов" in spoken
