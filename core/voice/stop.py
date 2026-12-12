"""Spoken words that cancel a live turn, including a tool that is still running."""

from __future__ import annotations

import re

# The utterance is the command itself. A longer sentence stays a normal turn.
_STOP = re.compile(
    r"^\s*(?:"
    r"стоп|"
    r"останови(?:ть|сь|те)?|"
    r"прекрати(?:ть|те)?|"
    r"закончи(?:ть|те)?"
    r")(?:\s+пожалуйста)?\s*[.!?…]*\s*$",
    re.IGNORECASE,
)


def is_stop_command(text: str) -> bool:
    """True when the caller said stop, остановить, прекрати, or закончи."""
    return bool(_STOP.match(text or ""))
