"""Show skill approve/reject on an open Holix Desktop dialogue."""

from __future__ import annotations

import json
import logging
from typing import Any

logger = logging.getLogger(__name__)

_sessions: set[Any] = set()


def bind_session(session: Any) -> None:
    _sessions.add(session)
    register()


def unbind_session(session: Any) -> None:
    _sessions.discard(session)


def register() -> None:
    from core.plugins.hooks import register_skill_notice_listener

    register_skill_notice_listener(_on_notice)


def session_profile(session: Any) -> str:
    hooks = getattr(session, "hooks", None)
    for attr in ("_profile", "profile"):
        value = str(getattr(hooks, attr, "") or "").strip()
        if value:
            return value
    return ""


def _targets(profile: str, conversation_id: str) -> list[Any]:
    alive = [
        session
        for session in list(_sessions)
        if not getattr(session, "closed", True) and session_profile(session) == profile
    ]
    if not conversation_id:
        return alive
    matched = [
        session
        for session in alive
        if str(getattr(session, "conversation_id", "") or "") == conversation_id
    ]
    return matched or alive


def _on_notice(payload: dict[str, Any]) -> None:
    profile = str(payload.get("profile") or "").strip()
    if not profile:
        return
    conversation_id = str(payload.get("conversation_id") or "").strip()
    for session in _targets(profile, conversation_id):
        try:
            session.offer_skill(payload)
        except Exception:
            logger.warning("desktop skill notice failed", exc_info=True)


def skill_event_args(payload: dict[str, Any]) -> str:
    tier = payload.get("tier") if isinstance(payload.get("tier"), dict) else {}
    return json.dumps(
        {
            "score": int(payload.get("quality_score") or 0),
            "tier_ru": str(tier.get("label_ru") or ""),
            "tier_en": str(tier.get("label_en") or ""),
            "action": str(payload.get("action") or "create"),
            "auto": bool(payload.get("auto_applied")),
        },
        ensure_ascii=False,
    )
