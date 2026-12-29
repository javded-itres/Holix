"""Prefix a user turn with the fragment they replied to."""

from __future__ import annotations

from typing import Any


def format_quoted_turn(text: str, quote: Any) -> str:
    body = (text or "").strip()
    if not isinstance(quote, dict):
        return body
    excerpt = " ".join(str(quote.get("text") or "").split())
    if not excerpt:
        return body
    excerpt = excerpt[:500]
    ref = str(quote.get("id") or "").strip()
    head = f"[Цитата {ref}]" if ref else "[Цитата]"
    quoted = f"{head} {excerpt}"
    if not body:
        return quoted
    return f"{quoted}\n\n{body}"
