"""Short notes bots in one group leave for each other."""

from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_LIMIT = 200
_LOCKS: dict[str, threading.Lock] = {}
_GUARD = threading.Lock()


def _path(profile: str) -> Path:
    from core.profile.names import profile_dir_for_name

    name = (profile or "default").strip() or "default"
    return profile_dir_for_name(name) / "data" / "bot_mail.json"


def _lock(path: Path) -> threading.Lock:
    key = str(path)
    with _GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _LOCKS[key] = lock
        return lock


def _read(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return []
    rows = payload.get("messages") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return []
    return [dict(row) for row in rows if isinstance(row, dict)]


def _write(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    blob = json.dumps({"messages": rows[-_LIMIT:]}, ensure_ascii=False, indent=2)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(blob + "\n", encoding="utf-8")
    os.replace(temporary, path)


def post_message(profile: str, group: str, sender: str, text: str) -> dict[str, Any] | None:
    """Append one note. Empty group or empty text is ignored."""
    label = (group or "").strip()
    body = (text or "").strip()
    if not label or not body:
        return None
    path = _path(profile)
    note = {
        "id": uuid.uuid4().hex[:12],
        "group": label,
        "sender": (sender or "").strip() or "bot",
        "text": body[:2000],
        "at": datetime.now(UTC).replace(microsecond=0).isoformat(),
    }
    with _lock(path):
        rows = _read(path)
        rows.append(note)
        _write(path, rows)
    return note


def recent_messages(profile: str, group: str, *, limit: int = 12) -> list[dict[str, Any]]:
    label = (group or "").strip()
    if not label:
        return []
    path = _path(profile)
    with _lock(path):
        rows = _read(path)
    matched = [row for row in rows if str(row.get("group") or "") == label]
    return matched[-max(1, limit) :]
