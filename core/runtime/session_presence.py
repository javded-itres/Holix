"""Which clients have a conversation open.

This is a warning, not a lock. A TUI and a Dialogue page can both stay open.
Each one is told that the other cannot see its unsaved edits.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

_TTL_S = 90.0


def _path(profile: str) -> Path | None:
    try:
        from core.profile.names import profile_dir_for_name

        return profile_dir_for_name(profile) / "data" / "session_presence.json"
    except Exception:
        return None


def _load(profile: str) -> dict[str, Any]:
    path = _path(profile)
    if path is None or not path.is_file():
        return {"sessions": {}}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"sessions": {}}
    if not isinstance(payload, dict):
        return {"sessions": {}}
    payload.setdefault("sessions", {})
    return payload


def _save(profile: str, payload: dict[str, Any]) -> None:
    path = _path(profile)
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _live(rows: list[Any], *, now: float) -> list[dict[str, Any]]:
    kept: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        client_id = str(row.get("client_id") or "").strip()
        kind = str(row.get("kind") or "").strip() or "client"
        try:
            seen = float(row.get("seen") or 0)
        except (TypeError, ValueError):
            seen = 0
        if not client_id or now - seen > _TTL_S:
            continue
        kept.append({"client_id": client_id, "kind": kind, "seen": seen})
    return kept


def touch(profile: str, conversation_id: str, client_id: str, kind: str) -> list[dict[str, Any]]:
    """Record this client and return the other live clients on the conversation."""
    client = (client_id or "").strip()
    if not client:
        return []
    now = time.time()
    payload = _load(profile)
    sessions = payload.setdefault("sessions", {})
    key = conversation_id or "default"
    rows = _live(sessions.get(key) or [], now=now)
    others = [row for row in rows if row["client_id"] != client]
    rows = others + [
        {"client_id": client, "kind": (kind or "client").strip() or "client", "seen": now}
    ]
    sessions[key] = rows
    _save(profile, payload)
    return others


def drop(profile: str, conversation_id: str, client_id: str) -> None:
    client = (client_id or "").strip()
    if not client:
        return
    payload = _load(profile)
    sessions = payload.setdefault("sessions", {})
    key = conversation_id or "default"
    rows = [
        row for row in _live(sessions.get(key) or [], now=time.time()) if row["client_id"] != client
    ]
    if rows:
        sessions[key] = rows
    else:
        sessions.pop(key, None)
    _save(profile, payload)


def peers(profile: str, conversation_id: str, *, exclude: str = "") -> list[dict[str, Any]]:
    payload = _load(profile)
    key = conversation_id or "default"
    rows = _live((payload.get("sessions") or {}).get(key) or [], now=time.time())
    if exclude:
        rows = [row for row in rows if row["client_id"] != exclude]
    return rows


def peer_warning(others: list[dict[str, Any]]) -> str:
    kinds = ", ".join(sorted({str(row.get("kind") or "client") for row in others}))
    return (
        "Эта сессия уже открыта в другом клиенте"
        + (f" ({kinds})" if kinds else "")
        + ". Он не видит правки, которые ещё не записаны в историю."
    )
