"""Skill proposals reach the open Holix Desktop dialogue."""

from __future__ import annotations

from types import SimpleNamespace

from core.plugins.hooks import notify_hooks
from core.skills.lifecycle import announce_skill_proposal
from core.voice.live import LiveVoiceSession
from core.voice.skill_notice import _on_notice


def _session(profile: str, conversation_id: str) -> LiveVoiceSession:
    return LiveVoiceSession(SimpleNamespace(_profile=profile), conversation_id=conversation_id)


def _payload(**extra: object) -> dict:
    body = {
        "profile": "dialogue",
        "conversation_id": "voice-1",
        "proposal_id": "pid-1",
        "name": "draw-cup",
        "description": "How to draw a cup",
        "quality_score": 42,
        "tier": {"label_ru": "Серебро", "label_en": "Silver"},
        "auto_applied": False,
        "action": "create",
    }
    body.update(extra)
    return body


def test_skill_card_goes_to_the_conversation_that_proposed_it() -> None:
    home = _session("dialogue", "voice-1")
    other = _session("dialogue", "voice-2")
    foreign = _session("default", "voice-1")
    try:
        _on_notice(_payload())
        event = home._events.get_nowait()
        assert event.type == "skill"
        assert event.state == "pending"
        assert event.tool_id == "pid-1"
        assert event.tool_name == "draw-cup"
        assert event.text == "How to draw a cup"
        assert "Серебро" in event.tool_args
        assert other._events.empty()
        assert foreign._events.empty()
    finally:
        home.close()
        other.close()
        foreign.close()


def test_skill_card_falls_back_to_open_dialogues_of_the_profile() -> None:
    home = _session("dialogue", "voice-9")
    try:
        _on_notice(_payload(conversation_id="voice-missing", auto_applied=True))
        event = home._events.get_nowait()
        assert event.state == "auto"
        assert "Silver" in event.tool_args
    finally:
        home.close()


def test_desktop_decision_uses_the_same_proposal_path(monkeypatch) -> None:
    home = _session("dialogue", "voice-1")
    seen: dict[str, object] = {}

    def decide(profile: str, proposal_id: str, *, approve: bool, locale: str | None = None) -> dict:
        seen.update(profile=profile, proposal_id=proposal_id, approve=approve, locale=locale)
        return {"ok": True, "message": "Skill принят"}

    monkeypatch.setattr("core.skills.decisions.decide_skill_proposal", decide)
    monkeypatch.setattr("core.skills.lifecycle.resolve_skill_locale", lambda _profile: "ru")
    try:
        assert home.decide_skill("pid-1", True)
        assert seen == {
            "profile": "dialogue",
            "proposal_id": "pid-1",
            "approve": True,
            "locale": "ru",
        }
        done = home._events.get_nowait()
        assert done.type == "skill"
        assert done.state == "done"
        assert done.text == "Skill принят"
    finally:
        home.close()


def test_announce_carries_the_source_conversation() -> None:
    seen: list[dict] = []
    notify_hooks.skill_notice_listeners.append(seen.append)
    try:
        payload = announce_skill_proposal(
            profile="dialogue",
            rec={
                "id": "pid-9",
                "name": "draw-cup",
                "description": "cup",
                "source_session": "voice-1",
                "quality_score": 42,
            },
            agent=None,
        )
    finally:
        notify_hooks.skill_notice_listeners[:] = [
            fn for fn in notify_hooks.skill_notice_listeners if fn is not seen.append
        ]
    assert payload["conversation_id"] == "voice-1"
    assert payload["proposal_id"] == "pid-9"
