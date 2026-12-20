"""Short-lived tickets for images and videos the dialogue page may show."""

from __future__ import annotations

import re
import secrets
from pathlib import Path

_SAVED = re.compile(r"Saved (image|video):\s+(.+)", re.IGNORECASE)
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
_LIMIT = 64


def media_kind(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in _IMAGE:
        return "image"
    if suffix in _VIDEO:
        return "video"
    return ""


def media_type(path: Path) -> str:
    return _TYPES.get(path.suffix.lower(), "application/octet-stream")


def saved_media(body: str) -> list[tuple[str, Path]]:
    """Files named in a generate_image or generate_video result."""
    found: list[tuple[str, Path]] = []
    seen: set[str] = set()
    for match in _SAVED.finditer(body or ""):
        raw = match.group(2).strip().strip("`").splitlines()[0].strip().rstrip(".,;")
        path = Path(raw)
        key = str(path)
        if key in seen:
            continue
        seen.add(key)
        found.append((match.group(1).lower(), path))
    return found


class MediaShelf:
    """Maps an unguessable token to one file inside a workspace."""

    def __init__(self) -> None:
        self._items: dict[str, Path] = {}
        self._by_path: dict[str, str] = {}
        self._order: list[str] = []

    def publish(self, path: Path, *, root: Path) -> tuple[str, str] | None:
        """Return ``(token, kind)`` when ``path`` is a media file under ``root``."""
        try:
            resolved = path.expanduser().resolve()
            base = root.expanduser().resolve()
        except OSError:
            return None
        if not resolved.is_file():
            return None
        try:
            resolved.relative_to(base)
        except ValueError:
            return None
        kind = media_kind(resolved)
        if not kind:
            return None
        key = str(resolved)
        existing = self._by_path.get(key)
        if existing and existing in self._items:
            return existing, kind
        token = secrets.token_urlsafe(16)
        while token in self._items or not _TOKEN.fullmatch(token):
            token = secrets.token_urlsafe(16)
        self._items[token] = resolved
        self._by_path[key] = token
        self._order.append(token)
        while len(self._order) > _LIMIT:
            old = self._order.pop(0)
            dropped = self._items.pop(old, None)
            if dropped is not None and self._by_path.get(str(dropped)) == old:
                self._by_path.pop(str(dropped), None)
        return token, kind

    def get(self, token: str) -> Path | None:
        if not _TOKEN.fullmatch(token or ""):
            return None
        path = self._items.get(token)
        if path is None or not path.is_file():
            return None
        return path

    def clear(self) -> None:
        self._items.clear()
        self._by_path.clear()
        self._order.clear()


shelf = MediaShelf()
