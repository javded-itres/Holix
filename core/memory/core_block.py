"""Short profile block that is true now and fits in every turn.

Long-term search still returns older facts. This file is the small set the
model should treat as current: names, machines, ports, agreements. The agent
proposes a replacement; it is stored only after the user accepts.
"""

from __future__ import annotations

from pathlib import Path

CORE_MAX_CHARS = 2048


def core_path(profile: str | None) -> Path | None:
    try:
        from core.profile.names import profile_dir_for_name

        root = profile_dir_for_name(profile)
    except Exception:
        return None
    return root / "data" / "memory" / "core.md"


def load_core_block(profile: str | None) -> str:
    path = core_path(profile)
    if path is None or not path.is_file():
        return ""
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def clip_core_block(text: str) -> str:
    body = (text or "").strip()
    if len(body) <= CORE_MAX_CHARS:
        return body
    return body[: CORE_MAX_CHARS - 1].rstrip() + "…"


def save_core_block(profile: str | None, text: str) -> str:
    path = core_path(profile)
    body = clip_core_block(text)
    if path is None:
        return body
    path.parent.mkdir(parents=True, exist_ok=True)
    if not body:
        path.unlink(missing_ok=True)
        return ""
    path.write_text(body + "\n", encoding="utf-8")
    return body


def format_core_block(profile: str | None) -> str:
    body = load_core_block(profile)
    if not body:
        return ""
    return (
        "## Current facts\n"
        "These facts are true for this profile now. They are loaded in full on every turn. "
        "Older values stay in long-term memory and are not repeated here.\n\n"
        f"{body}"
    )


def format_memory_preamble(profile: str | None) -> str:
    """Core facts plus a one-line note when a nightly review draft is waiting."""
    parts: list[str] = []
    core = format_core_block(profile)
    if core:
        parts.append(core)
    try:
        from core.memory.consolidate import nightly_note

        note = nightly_note(profile)
    except Exception:
        note = ""
    if note:
        parts.append(note)
    return "\n\n".join(parts)
