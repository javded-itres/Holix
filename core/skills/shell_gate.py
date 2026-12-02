"""Refuse inline shell in a skill body before the model sees it.

Claude-style skills expand ``!`command` `` when the skill loads. Holix does
not run that command. The text is replaced so the model is not handed a shell
snippet to copy. A skill opts in with frontmatter ``allow_inline_shell: true``.
"""

from __future__ import annotations

import re

_INLINE_SHELL = re.compile(r"!`([^`]*)`")


def gate_skill_markdown(body: str, *, allow: bool = False) -> tuple[str, int]:
    """Return the body the model may see, and how many snippets were removed."""
    text = body or ""
    if allow or "!`" not in text:
        return text, 0
    count = len(_INLINE_SHELL.findall(text))
    if count == 0:
        return text, 0
    cleaned = _INLINE_SHELL.sub("[inline shell refused]", text)
    return cleaned, count
