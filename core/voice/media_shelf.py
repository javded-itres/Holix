"""Tickets for images and videos the dialogue page may show.

The token map is kept on disk so reopening Desktop still serves the same
files. Tests leave the map in memory so a suite cannot rewrite the home shelf.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import sys
import threading
from pathlib import Path
from urllib.parse import unquote, urlparse

_SAVED = re.compile(r"Saved (image|video):\s+(.+)", re.IGNORECASE)
_EXT = r"(?:png|jpe?g|gif|webp|mp4|webm|mov|m4v)"
# Absolute, home, Windows drive, or file:// path. Spaces only inside quotes.
_ROOT = r"(?:~|/|[A-Za-z]:[\\/])"
_QUOTED = re.compile(
    rf"""(?P<q>['"`])(?P<path>(?:file://)?{_ROOT}[^'"`\n]+?\.{_EXT})(?P=q)""",
    re.IGNORECASE,
)
_BARE = re.compile(
    rf"""(?P<path>(?:file://)?{_ROOT}[^\s'"`<>|*?\n]+?\.{_EXT})""",
    re.IGNORECASE,
)
_TOKEN = re.compile(r"^[A-Za-z0-9_-]{8,128}$")
_IMAGE = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
_VIDEO = {".mp4", ".webm", ".mov", ".m4v"}
_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".m4v": "video/mp4",
}
_LIMIT = 100
_LIBRARY_LIMIT = 100


def media_kind(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in _IMAGE:
        return "image"
    if suffix in _VIDEO:
        return "video"
    return ""


def media_type(path: Path) -> str:
    return _TYPES.get(path.suffix.lower(), "application/octet-stream")


def _clean_media_path(raw: str) -> Path | None:
    text = (raw or "").strip().strip("`").splitlines()[0].strip()
    text = text.strip("\"'").rstrip(".,;:)]}>\"'")
    if not text:
        return None
    if text.lower().startswith("file:"):
        parsed = urlparse(text)
        if parsed.scheme != "file":
            return None
        text = unquote(parsed.path or "")
        if not text:
            return None
    elif "://" in text:
        return None
    return Path(text)


def _local_span(body: str, start: int) -> bool:
    """Reject a slash that belongs to http:// or https://, not a local path."""
    head = body[max(0, start - 8) : start].lower()
    return not head.endswith(":/") and not head.endswith("://")


def saved_media(body: str) -> list[tuple[str, Path]]:
    """Files named on a ``Saved image:`` or ``Saved video:`` line."""
    found: list[tuple[str, Path]] = []
    seen: set[str] = set()
    for match in _SAVED.finditer(body or ""):
        path = _clean_media_path(match.group(2))
        if path is None:
            continue
        key = str(path)
        if key in seen:
            continue
        seen.add(key)
        found.append((match.group(1).lower(), path))
    return found


def named_media(body: str) -> list[Path]:
    """Image and video paths a tool result or reply actually names.

    ``Saved image:`` and ``Saved video:`` keep relative names, resolved later
    against the workspace. Any other hit must be an absolute path, a home
    path, or a ``file://`` URL, so a word like ``notes.png`` in prose is not
    treated as a file. Web URLs are ignored.
    """
    text = body or ""
    found: list[Path] = []
    seen: set[str] = set()

    def add(path: Path | None) -> None:
        if path is None:
            return
        key = str(path)
        if key in seen:
            return
        seen.add(key)
        found.append(path)

    for _kind, path in saved_media(text):
        add(path)
    for pattern in (_QUOTED, _BARE):
        for match in pattern.finditer(text):
            if not _local_span(text, match.start("path")):
                continue
            add(_clean_media_path(match.group("path")))
    return found


class MediaShelf:
    """Maps an unguessable token to one image or video file."""

    def __init__(self, *, store: Path | None = None, remember: bool | None = None) -> None:
        self._items: dict[str, Path] = {}
        self._by_path: dict[str, str] = {}
        self._order: list[str] = []
        self._store = store
        self._remember = remember
        self._lock = threading.Lock()
        self._load()

    def _remembering(self) -> bool:
        if self._remember is not None:
            return self._remember
        return "pytest" not in sys.modules

    def _store_file(self) -> Path | None:
        if not self._remembering():
            return None
        if self._store is not None:
            return self._store
        try:
            from core.env_loader import holix_home

            return holix_home() / "data" / "media_shelf.json"
        except Exception:
            return None

    def _load(self) -> None:
        path = self._store_file()
        if path is None or not path.is_file():
            return
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return
        rows = payload.get("items") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            return
        with self._lock:
            for row in rows:
                if not isinstance(row, dict):
                    continue
                token = str(row.get("token") or "")
                raw = str(row.get("path") or "")
                if not _TOKEN.fullmatch(token) or not raw or token in self._items:
                    continue
                try:
                    resolved = Path(raw).expanduser().resolve()
                except (OSError, RuntimeError, ValueError):
                    continue
                if not resolved.is_file() or not media_kind(resolved):
                    continue
                key = str(resolved)
                if key in self._by_path:
                    continue
                self._items[token] = resolved
                self._by_path[key] = token
                self._order.append(token)
            self._trim()

    def _trim(self) -> None:
        while len(self._order) > _LIMIT:
            old = self._order.pop(0)
            dropped = self._items.pop(old, None)
            if dropped is not None and self._by_path.get(str(dropped)) == old:
                self._by_path.pop(str(dropped), None)

    def _save(self) -> None:
        path = self._store_file()
        if path is None:
            return
        rows = [
            {"token": token, "path": str(self._items[token])}
            for token in self._order
            if token in self._items
        ]
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            blob = json.dumps({"items": rows}, ensure_ascii=False)
            temporary = path.with_suffix(".json.tmp")
            temporary.write_text(blob, encoding="utf-8")
            os.replace(temporary, path)
        except OSError:
            return

    def publish(
        self,
        path: Path,
        *,
        root: Path | None = None,
        flush: bool = True,
    ) -> tuple[str, str] | None:
        """Return ``(token, kind)`` when ``path`` is an existing image or video.

        An absolute path is accepted from any directory. A relative path is
        resolved only against ``root``. The HTTP route still serves the file
        by this token, not by a caller-supplied path. The same file keeps its
        token, and that token moves to the newest end of the shelf.
        """
        try:
            candidate = Path(path).expanduser()
            if not candidate.is_absolute():
                if root is None:
                    return None
                candidate = Path(root).expanduser().resolve() / candidate
            resolved = candidate.resolve()
        except (OSError, RuntimeError, ValueError):
            return None
        if not resolved.is_file():
            return None
        kind = media_kind(resolved)
        if not kind:
            return None
        key = str(resolved)
        with self._lock:
            existing = self._by_path.get(key)
            if existing and existing in self._items:
                if existing in self._order:
                    self._order.remove(existing)
                    self._order.append(existing)
                if flush:
                    self._save()
                return existing, kind
            token = secrets.token_urlsafe(16)
            while token in self._items or not _TOKEN.fullmatch(token):
                token = secrets.token_urlsafe(16)
            self._items[token] = resolved
            self._by_path[key] = token
            self._order.append(token)
            self._trim()
            if flush:
                self._save()
            return token, kind

    def flush(self) -> None:
        with self._lock:
            self._save()

    def get(self, token: str) -> Path | None:
        if not _TOKEN.fullmatch(token or ""):
            return None
        with self._lock:
            path = self._items.get(token)
        if path is None or not path.is_file():
            return None
        return path

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
            self._by_path.clear()
            self._order.clear()
            self._save()


def _remember_folder(path: Path, folders: list[Path], seen: set[str]) -> None:
    try:
        resolved = path.expanduser().resolve()
    except (OSError, RuntimeError, ValueError):
        return
    key = str(resolved)
    if key in seen:
        return
    seen.add(key)
    folders.append(resolved)


def media_folders(profile: str) -> list[Path]:
    """``media`` directories for this profile: workspace root and session pins.

    The profile file is read as YAML. Saving the profile would resolve secrets
    and rewrite ``config.yaml``.
    """
    from core.profile.names import ProfileNameError, profile_dir_for_name

    try:
        root = profile_dir_for_name(profile or "default")
    except (ProfileNameError, OSError):
        return []
    folders: list[Path] = []
    seen: set[str] = set()
    config_path = root / "config.yaml"
    if config_path.is_file():
        try:
            import yaml

            data = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        except Exception:
            data = {}
        if isinstance(data, dict):
            workspace = str(data.get("workspace_root") or "").strip()
            if workspace:
                _remember_folder(Path(workspace) / "media", folders, seen)
    active = root / "data" / "sdd_active.json"
    if active.is_file():
        try:
            payload = json.loads(active.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            payload = {}
        sessions = payload.get("sessions") if isinstance(payload, dict) else None
        if isinstance(sessions, dict):
            for raw in sessions.values():
                if not isinstance(raw, dict):
                    continue
                for field in ("project_root", "worktree"):
                    text = str(raw.get(field) or "").strip()
                    if text:
                        _remember_folder(Path(text) / "media", folders, seen)
    return folders


def profile_library(profile: str, *, limit: int = _LIBRARY_LIMIT) -> list[dict[str, str]]:
    """Newest images and videos in this profile's media folders.

    Each file is published on the process shelf, so ``/v1/voice/media/{token}``
    can serve it after a restart. Blend files and other non-media names are skipped.
    """
    found: list[Path] = []
    seen: set[str] = set()
    for folder in media_folders(profile):
        try:
            if not folder.is_dir():
                continue
            entries = list(folder.iterdir())
        except OSError:
            continue
        for path in entries:
            try:
                if not path.is_file() or not media_kind(path):
                    continue
                resolved = path.resolve()
            except (OSError, RuntimeError, ValueError):
                continue
            key = str(resolved)
            if key in seen:
                continue
            seen.add(key)
            found.append(resolved)

    def _mtime(path: Path) -> float:
        try:
            return path.stat().st_mtime
        except OSError:
            return 0.0

    found.sort(key=_mtime)
    chosen = found[-max(0, limit) :]
    items: list[dict[str, str]] = []
    for path in chosen:
        published = shelf.publish(path, flush=False)
        if published is None:
            continue
        token, kind = published
        items.append(
            {
                "token": token,
                "name": path.name,
                "kind": kind,
                "mime": media_type(path),
            }
        )
    shelf.flush()
    items.reverse()
    return items


shelf = MediaShelf()
