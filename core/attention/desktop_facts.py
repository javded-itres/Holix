"""Facts Holix Desktop reports for the signed-in profile.

An app name never becomes a tip. A file path is kept only when it sits in a
folder pinned to one of this profile's sessions, and it enters a session only
if the person accepts a tip that used it.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

_observations: dict[str, dict[str, Any]] = {}
_FRESH_SECONDS = 600


def reset_observations() -> None:
    _observations.clear()


def pinned_directories(profile: str) -> list[str]:
    """Directories this profile has pinned. Home and the disk root are refused."""
    name = (profile or "").strip()
    found: list[str] = []
    if not name:
        return found
    try:
        from core.sdd.change_workspace import _CACHE, _LOCK, _ensure_loaded, _parse

        with _LOCK:
            _ensure_loaded(name)
            rows = list((_CACHE.get(name) or {}).values())
        for raw in rows:
            active = _parse(raw if isinstance(raw, dict) else None)
            if active is None:
                continue
            for candidate in (active.worktree, active.project_root):
                safe = _safe_root(candidate)
                if safe:
                    found.append(safe)
                    break
    except Exception:
        pass
    try:
        from core.runtime.session_worktree import _load

        sessions = _load(name).get("sessions") or {}
        if isinstance(sessions, dict):
            for row in sessions.values():
                if isinstance(row, dict):
                    safe = _safe_root(str(row.get("worktree") or ""))
                    if safe:
                        found.append(safe)
    except Exception:
        pass
    unique: list[str] = []
    for path in found:
        if path not in unique:
            unique.append(path)
    return unique[:8]


def note_desktop_facts(
    profile: str,
    *,
    app: str = "",
    title: str = "",
    paths: list[str] | None = None,
    locked: bool = False,
) -> dict[str, Any]:
    """Remember a fact for this profile. A locked screen drops what was stored."""
    name = (profile or "").strip()
    if not name:
        return {"stored": False, "profile": ""}
    if locked:
        _observations.pop(name, None)
        return {"stored": False, "profile": name, "locked": True}
    current = _observations.setdefault(name, {"app": "", "title": "", "paths": []})
    if app.strip():
        current["app"] = app.strip()[:120]
    if title.strip():
        current["title"] = title.strip()[:200]
    now = time.time()
    known = {str(row.get("path") or "") for row in current["paths"] if isinstance(row, dict)}
    fresh: list[str] = []
    for path in (paths or [])[:8]:
        resolved = _canonical_pinned(name, path)
        if not resolved:
            continue
        current["paths"] = [
            row for row in current["paths"] if str(row.get("path") or "") != resolved
        ]
        current["paths"].append({"path": resolved, "name": Path(resolved).name, "at": now})
        if resolved not in known:
            fresh.append(resolved)
    current["paths"] = current["paths"][-8:]
    if fresh:
        _annotate(name, fresh)
    return {"stored": True, "profile": name, "paths": len(current["paths"])}


def observation(profile: str) -> dict[str, Any]:
    row = _observations.get((profile or "").strip()) or {}
    return {
        "app": str(row.get("app") or ""),
        "title": str(row.get("title") or ""),
        "paths": [
            str(item.get("path") or "") for item in row.get("paths") or [] if isinstance(item, dict)
        ],
    }


def outside_edit_preview(
    profile: str,
    tool_name: str,
    arguments: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """A file the turn is about to change was just edited outside this session."""
    target = _argument_path(arguments or {})
    if not target:
        return None
    wanted = Path(target).name
    if not wanted:
        return None
    now = time.time()
    for row in (_observations.get((profile or "").strip()) or {}).get("paths") or []:
        if not isinstance(row, dict):
            continue
        try:
            stamp = float(row.get("at") or 0)
        except (TypeError, ValueError):
            continue
        if now - stamp > _FRESH_SECONDS:
            continue
        if str(row.get("name") or "") != wanted and str(row.get("path") or "") != target:
            continue
        verb = "Удаление затрёт" if (tool_name or "") == "delete_file" else "Запись хода затрёт"
        return {
            "cost": f"Файл «{wanted}» только что изменён снаружи. {verb} эту правку.",
            "options": [
                {"id": "wait", "label": "Подождать"},
                {"id": "today", "label": "Всё равно записать"},
            ],
        }
    return None


def _annotate(profile: str, paths: list[str]) -> None:
    """Add a filename to a tip that already talks about that file."""
    try:
        from core.attention.collect import open_book
    except Exception:
        return
    book = open_book(profile)
    for path in paths:
        name = Path(path).name
        if not name:
            continue
        suffix = f"Снаружи изменён файл «{name}»."
        for episode in book.pending_previews():
            text = str(episode.get("text") or "")
            if name not in text or suffix in text:
                continue
            book.annotate_episode(str(episode.get("id") or ""), suffix)


def _argument_path(arguments: dict[str, Any]) -> str:
    for key in ("path", "file", "file_path"):
        raw = arguments.get(key)
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
    return ""


_BROAD_HOME = frozenset(
    {"Downloads", "Desktop", "Documents", "Movies", "Music", "Pictures", "Library"}
)


def _normalized_absolute(raw: str) -> str:
    """Absolute path with ``~`` expanded. No filesystem access."""
    text = (raw or "").strip()
    if not text or "\x00" in text:
        return ""
    resolved = os.path.normpath(os.path.expanduser(text))
    if not os.path.isabs(resolved):
        return ""
    return resolved


def _refused_root(resolved: str) -> bool:
    """Home, the disk root, temp, and the broad home folders are not pins."""
    home = os.path.normpath(os.path.expanduser("~"))
    if resolved in {"/", "/Users", "/tmp", "/private/tmp", home}:
        return True
    return os.path.dirname(resolved) == home and os.path.basename(resolved) in _BROAD_HOME


def _canonical_pinned(profile: str, raw: str) -> str:
    """Resolved file path when it stays inside a pinned directory."""
    from core.paths import PathTraversalError, realpath_under

    expanded = _normalized_absolute(raw)
    if not expanded or _refused_root(expanded):
        return ""
    for root in pinned_directories(profile):
        base = os.path.normpath(root)
        if not base or (expanded != base and not expanded.startswith(base + os.sep)):
            continue
        relative = os.path.relpath(expanded, base)
        if relative.startswith("..") or relative == ".":
            continue
        try:
            resolved = realpath_under(base, relative)
        except PathTraversalError:
            continue
        if resolved.is_dir():
            continue
        if resolved.is_file() or resolved.parent.is_dir():
            return str(resolved)
    return ""


def _safe_root(raw: str) -> str:
    """Pin directory as a normalized absolute path. Existence is not checked."""
    resolved = _normalized_absolute(raw)
    if not resolved or _refused_root(resolved):
        return ""
    return resolved
