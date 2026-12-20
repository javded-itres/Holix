"""Turn a markdown reply into short speech without eating the chat text."""

from __future__ import annotations

import re

_FENCE = re.compile(r"```[\s\S]*?```")
_CODE = re.compile(r"`([^`]+)`")
_IMAGE = re.compile(r"!\[([^\]]*)\]\([^)]+\)")
_LINK = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_HEAD = re.compile(r"^#{1,6}\s*", re.MULTILINE)
_MARK = re.compile(r"[*_]{1,3}([^*_\n]+)[*_]{1,3}")
_BULLET = re.compile(r"^\s*[-*+]\s+", re.MULTILINE)
_NUMBER = re.compile(r"^\s*\d+\.\s+", re.MULTILINE)
_SPACE = re.compile(r"\s+")
# Эмодзи, пиктограммы, флаги, variation selectors и ZWJ: TTS на них срывается
# (silero меняет голос/выдаёт артефакты). В чате они остаются, в речи — нет.
_EMOJI = re.compile(
    "["
    "\U0001f000-\U0001faff"
    "\U00002600-\U000027bf"
    "\U00002b00-\U00002bff"
    "\U00002190-\U000021ff"
    "\U00002300-\U000023ff"
    "\U000025a0-\U000025ff"
    "\U0000fe00-\U0000fe0f"
    "\U0000200d"
    "\U000020e3"
    "\U0000200b-\U0000200f"
    "\U00002060"
    "\U0000feff"
    "]+"
)
_ELLIPSIS = re.compile(r"(?:\u2026|\.{2,})")
_REPEAT = re.compile(r"([!?])\1+")
_DASH = re.compile(r"\s*[\u2013\u2014]\s*")
_RULE = re.compile(r"^\s*(?:-{3,}|\*{3,}|_{3,}|[\s|:\-]{3,})\s*$", re.MULTILINE)
_QUOTE = re.compile(r"^\s*>\s?", re.MULTILINE)
_PIPE = re.compile(r"\s*\|\s*")
# Символы, которые выбранный голос либо не читает, либо читает «роботом».
# Значимые заменяем словами, остальное вырезаем.
_SPEAK_SYMBOLS = (
    ("%", " процентов "),
    ("№", " номер "),
    ("+", " плюс "),
    ("=", " равно "),
    ("&", " и "),
    ("×", " умножить "),
    ("÷", " делить "),
    ("±", " плюс-минус "),
    ("≈", " примерно "),
    ("€", " евро "),
    ("$", " долларов "),
    ("₽", " рублей "),
    ("£", " фунтов "),
)
_CELSIUS = re.compile(r"(?<=\d)\s*\u00B0\s*[CС]\b", re.IGNORECASE)
_FAHRENHEIT = re.compile(r"(?<=\d)\s*\u00B0\s*F\b", re.IGNORECASE)
_DEGREE = re.compile(r"(?<=\d)\s*\u00B0")
_UNSAFE = re.compile(r"[^0-9A-Za-z\u0400-\u04FF\s.,!?;:\-']")
_EDGE = re.compile(r"^[\s,;:]+|[\s,;:]+$")
_LETTER = re.compile(r"[0-9A-Za-z\u0400-\u04FF]")


def plain_speech(text: str) -> str:
    """Words to say. Markup, links, and picture addresses stay off the audio."""
    body = _FENCE.sub(" ", text or "")
    body = _CODE.sub(r"\1", body)
    body = _IMAGE.sub(r"\1", body)
    body = _LINK.sub(r"\1", body)
    body = _HEAD.sub("", body)
    body = _MARK.sub(r"\1", body)
    body = _BULLET.sub("", body)
    body = _NUMBER.sub("", body)
    body = _RULE.sub(" ", body)
    body = _QUOTE.sub("", body)
    body = _PIPE.sub(", ", body)
    body = _EMOJI.sub(" ", body)
    body = _CELSIUS.sub(" градусов Цельсия", body)
    body = _FAHRENHEIT.sub(" градусов Фаренгейта", body)
    body = _DEGREE.sub(" градусов", body)
    for symbol, word in _SPEAK_SYMBOLS:
        body = body.replace(symbol, word)
    body = _UNSAFE.sub(" ", body)
    body = _ELLIPSIS.sub(". ", body)
    body = _REPEAT.sub(r"\1", body)
    body = _DASH.sub(", ", body)
    body = _SPACE.sub(" ", body).strip()
    body = re.sub(r"\s+([,.;:!?])", r"\1", body)
    body = re.sub(r"([!?])\.+", r"\1", body)
    body = _EDGE.sub("", body)
    # Строка из одних эмодзи/знаков не должна попадать в синтез вовсе.
    if not _LETTER.search(body):
        return ""
    return body


def split_for_voice(
    buffer: str,
    *,
    min_chars: int = 12,
    max_chars: int = 160,
) -> tuple[str, str, str]:
    """One piece of a live reply.

    The first value keeps markdown and the line break for the chat.
    The second is the same piece with markup removed, for speech.
    The third is the rest of the buffer.
    """
    for index, char in enumerate(buffer):
        if char in ".!?…" and index + 1 >= min_chars:
            display = buffer[: index + 1]
            rest = buffer[index + 1 :].lstrip()
            return display, plain_speech(display), rest
        if char == "\n" and buffer[:index].strip():
            display = buffer[: index + 1]
            rest = buffer[index + 1 :]
            return display, plain_speech(buffer[:index]), rest
    if len(buffer) >= max_chars:
        cut = buffer.rfind(" ", 0, max_chars)
        if cut < min_chars:
            cut = max_chars
        display = buffer[:cut]
        rest = buffer[cut:].lstrip()
        return display, plain_speech(display), rest
    return "", "", buffer
