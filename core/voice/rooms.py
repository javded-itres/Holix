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
    """Sessions that outlive one browser tab.

    Without a conversation id there is one room per user, so a refresh rejoins
    the same dialogue. With an id, each chat keeps its own live run.
    """

    def __init__(self) -> None:
        self._rooms: dict[tuple[str, ...], LiveVoiceSession] = {}

    @staticmethod
    def _key(profile: str, user: str, conversation_id: str = "") -> tuple[str, ...]:
        base = ((profile or "default").strip() or "default", (user or "local").strip() or "local")
        conversation = (conversation_id or "").strip()
        if not conversation:
            return base
        return (base[0], base[1], conversation)

    async def acquire(
        self,
        profile: str,
        user: str,
        factory: Callable[[], Awaitable[LiveVoiceSession]],
        conversation_id: str = "",
    ) -> LiveVoiceSession:
        key = self._key(profile, user, conversation_id)
        current = self._rooms.get(key)
        if current is not None and not current.closed:
            return current
        session = await factory()
        owner = (key[0], key[1])
        session._story_owner = owner
        session._story_path = story_path(
            owner[0], owner[1], getattr(session, "conversation_id", "") or conversation_id
        )
        session.load_story()
        session.ensure_started()
        self._rooms[key] = session
        return session

    def drop(self, profile: str, user: str, conversation_id: str = "") -> None:
        self._rooms.pop(self._key(profile, user, conversation_id), None)


rooms = DialogueRooms()
