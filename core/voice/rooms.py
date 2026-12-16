"""One live dialogue for a user on a profile. A browser refresh rejoins it."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.voice.live import LiveVoiceSession

_SAFE = re.compile(r"[^A-Za-z0-9_-]+")


def story_path(profile: str, user: str, conversation_id: str = ""):
    """Where this user's dialogue is stored on the profile.

    Each conversation has its own file. The path without a conversation id is
    the older single-file layout.
    """
    from core.profile.names import profile_dir_for_name

    safe_user = _SAFE.sub("_", (user or "local").strip())[:80] or "local"
    safe_profile = (profile or "default").strip() or "default"
    folder = profile_dir_for_name(safe_profile) / "voice_rooms"
    if not (conversation_id or "").strip():
        return folder / f"{safe_user}.json"
    safe_conversation = _SAFE.sub("_", conversation_id.strip())[:80] or "voice"
    return folder / safe_user / f"{safe_conversation}.json"


class DialogueRooms:
    """Sessions that outlive one browser tab."""

    def __init__(self) -> None:
        self._rooms: dict[tuple[str, str], LiveVoiceSession] = {}

    async def acquire(
        self,
        profile: str,
        user: str,
        factory: Callable[[], Awaitable[LiveVoiceSession]],
    ) -> LiveVoiceSession:
        key = ((profile or "default").strip() or "default", (user or "local").strip() or "local")
        current = self._rooms.get(key)
        if current is not None and not current.closed:
            return current
        session = await factory()
        session._story_owner = key
        session._story_path = story_path(key[0], key[1], getattr(session, "conversation_id", ""))
        session.load_story()
        session.ensure_started()
        self._rooms[key] = session
        return session

    def drop(self, profile: str, user: str) -> None:
        key = ((profile or "default").strip() or "default", (user or "local").strip() or "local")
        self._rooms.pop(key, None)


rooms = DialogueRooms()
