"""The live dialogue that is running the current turn."""

from __future__ import annotations

from contextvars import ContextVar, Token

_current: ContextVar[object | None] = ContextVar("holix_voice_session", default=None)


def bind_voice_session(session: object) -> Token[object | None]:
    return _current.set(session)


def reset_voice_session(token: Token[object | None]) -> None:
    _current.reset(token)


def current_voice_session() -> object | None:
    return _current.get()
