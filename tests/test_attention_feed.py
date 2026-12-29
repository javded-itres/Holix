"""Advice stays inside one profile and enters a session only when accepted."""

from __future__ import annotations

from core.attention.feed import build_episodes, visible_episodes
from core.attention.store import DecisionBook


def _book(tmp_path):
    return DecisionBook(tmp_path / "attention.json")


def test_unanswered_question_becomes_an_episode() -> None:
    episodes = build_episodes(
        "dialogue",
        questions=[
            {
                "profile": "dialogue",
                "request_id": "subq_1",
                "question": "Включить terminal?",
                "conversation_id": "voice-1",
                "session_id": "sess_1",
                "questions": [
                    {
                        "options": [
                            {"id": "yes", "label": "Да"},
                            {"id": "no", "label": "Нет"},
                        ]
                    }
                ],
            }
        ],
    )
    assert len(episodes) == 1
    assert episodes[0]["id"] == "ask:subq_1"
    assert episodes[0]["state"] == "pending"
    assert episodes[0]["options"][0]["label"] == "Да"


def test_other_profile_is_invisible() -> None:
    episodes = build_episodes(
        "dialogue",
        questions=[{"profile": "other", "request_id": "q", "question": "Чужой вопрос"}],
        processes=[
            {
                "profile": "other",
                "id": "proc",
                "running": False,
                "exit_code": 1,
                "label": "build",
            }
        ],
    )
    assert episodes == []


def test_quiet_success_is_silent() -> None:
    episodes = build_episodes(
        "dialogue",
        processes=[{"profile": "dialogue", "id": "proc", "running": False, "exit_code": 0}],
        tasks=[
            {"profile": "dialogue", "id": "task", "status": "running", "description": "ещё идет"}
        ],
        todos=[
            {
                "profile": "dialogue",
                "session_id": "s",
                "content": "пункт",
                "status": "pending",
                "quiet_seconds": 10,
            }
        ],
    )
    assert episodes == []


def test_failed_process_is_one_episode() -> None:
    episodes = build_episodes(
        "dialogue",
        processes=[
            {
                "profile": "dialogue",
                "id": "proc",
                "running": False,
                "exit_code": 2,
                "label": "pytest",
                "log_tail": "AssertionError",
                "session_id": "sess",
                "conversation_id": "voice",
            }
        ],
    )
    assert len(episodes) == 1
    assert episodes[0]["id"] == "process:proc:exit"
    assert "AssertionError" in episodes[0]["text"]


def test_accept_writes_a_line_and_reject_does_not(tmp_path) -> None:
    book = _book(tmp_path)
    episode = build_episodes(
        "dialogue",
        questions=[
            {
                "profile": "dialogue",
                "request_id": "subq_1",
                "question": "Перенести встречу?",
                "options": [{"id": "tomorrow", "label": "На завтра"}],
                "session_id": "sess",
                "conversation_id": "voice",
            }
        ],
    )[0]
    rejected = book.apply(episode, "reject")
    assert rejected["written"] is False
    assert rejected["text"] == ""
    assert book.state(episode["id"]) == "rejected"

    fresh = DecisionBook(tmp_path / "other.json")
    accepted = fresh.apply(episode, "accept", "tomorrow")
    assert accepted["written"] is True
    assert "Перенести встречу?" in accepted["text"]
    assert "На завтра" in accepted["text"]
    again = fresh.apply(episode, "accept", "tomorrow")
    assert again["written"] is False


def test_repeat_snapshot_does_not_raise_a_second_tip(tmp_path) -> None:
    book = _book(tmp_path)
    episode = {
        "id": "ask:subq_1",
        "profile": "dialogue",
        "session_id": "sess",
        "text": "Вопрос",
        "options": [],
        "state": "pending",
    }
    book.apply(episode, "reject")
    visible = visible_episodes([episode, dict(episode)], book, now=1_000.0)
    assert visible == []
