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
    return _SPACE.sub(" ", body).strip()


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
