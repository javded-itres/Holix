"""An irreversible step waits only when this profile already has a concrete cost."""

from __future__ import annotations

import json

from core.attention.collect import collect_episodes
from core.attention.preview import (
    begin_turn,
    calendar_preview,
    consider_action,
    parse_preview,
    pauses_for_review,
    release_preview,
    remember_tool_result,
)
from core.attention.store import DecisionBook

_SNAPSHOT = {
    "profile": "dialogue",
    "request": "забронируй сегодня с 12 до 14",
    "calendar": {
        "today": {
            "requested": {"start": "12:00", "end": "14:00"},
            "only_long_free_block": {"start": "12:00", "end": "14:00"},
        },
        "tomorrow": {"participants_free": True},
    },
}


def _book(tmp_path) -> DecisionBook:
    book = DecisionBook(tmp_path / "attention.json")
    book.set_enabled(True)
    return book


def _arm(profile: str = "dialogue") -> None:
    begin_turn("забронируй сегодня с 12 до 14")
    remember_tool_result(
        profile, "read_file", json.dumps(_SNAPSHOT | {"profile": profile}, ensure_ascii=False)
    )


def test_calendar_snapshot_names_the_cost_and_three_paths() -> None:
    review = calendar_preview("dialogue", _SNAPSHOT["request"], [_SNAPSHOT])
    labels = [item["label"] for item in review["options"]]
    assert "цельного блока" in review["cost"]
    assert "Завтра" in review["cost"]
    assert labels == ["Перенести на завтра", "Сократить", "Всё равно сегодня"]
    assert calendar_preview("dialogue", "забронируй", [dict(_SNAPSHOT, profile="other")]) is None


def test_empty_and_generic_model_output_is_dropped() -> None:
    assert parse_preview("") is None
    assert parse_preview("не json") is None
    assert parse_preview('{"proceed": true}') is None
    assert (
        parse_preview('{"cost": "кажется, вы заняты", "options": [{"id": "a", "label": "Ладно"}]}')
        is None
    )


def test_read_does_not_wait() -> None:
    assert pauses_for_review("read_file", {}) is False
    assert pauses_for_review("grep", {"pattern": "x"}) is False
    assert pauses_for_review("delete_file", {"path": "a"}) is True
    assert pauses_for_review("notebook_edit", {}) is False


async def test_accept_move_writes_the_choice_and_does_not_book_today(tmp_path, monkeypatch) -> None:
    book = _book(tmp_path)
    monkeypatch.setattr("core.attention.preview.open_book", lambda profile: book)
    _arm()
    ran: list[str] = []

    class Memory:
        def __init__(self) -> None:
            self.rows: list[tuple] = []

        async def save_message(self, conversation_id, role, text, metadata) -> None:
            self.rows.append((conversation_id, role, text, metadata))

    memory = Memory()

    async def execute() -> str:
        ran.append("today")
        return "booked"

    async def settle(episode: dict) -> tuple[str, str]:
        result = book.apply(episode, "accept", "move")
        await memory.save_message(
            "voice-1", "user", result["text"], {"type": "advice", "id": episode["id"]}
        )
        return "accept", "move"

    outcome = await consider_action(
        profile="dialogue",
        conversation_id="voice-1",
        tool_name="book_calendar",
        arguments={},
        execute=execute,
        settle=settle,
    )
    assert ran == []
    assert "Перенести на завтра" in outcome
    assert "Решение: Перенести на завтра" in memory.rows[0][2]
    assert memory.rows[0][3]["type"] == "advice"
    listed = collect_episodes("dialogue", [], None, book)
    assert listed == [] or listed[0]["state"] != "pending"


async def test_reject_leaves_history_clear_and_books_today(tmp_path, monkeypatch) -> None:
    book = _book(tmp_path)
    monkeypatch.setattr("core.attention.preview.open_book", lambda profile: book)
    _arm()
    ran: list[str] = []

    async def execute() -> str:
        ran.append("today")
        return "booked-today"

    async def settle(episode: dict) -> tuple[str, str]:
        book.apply(episode, "reject", "")
        release_preview(episode["id"], "reject", "")
        return "reject", ""

    outcome = await consider_action(
        profile="dialogue",
        conversation_id="voice-1",
        tool_name="book_calendar",
        arguments={},
        execute=execute,
        settle=settle,
    )
    assert outcome == "booked-today"
    assert ran == ["today"]
    assert book.pending_previews() == []
    assert book.state(next(iter(book._decisions))) == "rejected"


async def test_empty_model_does_not_stop_the_turn(tmp_path, monkeypatch) -> None:
    book = _book(tmp_path)
    monkeypatch.setattr("core.attention.preview.open_book", lambda profile: book)
    begin_turn("удали черновик")
    remember_tool_result("dialogue", "read_file", "Черновик лежит в notes/draft.md")
    called = {"model": 0}

    async def complete(agent, prompt: str) -> str:
        called["model"] += 1
        return ""

    async def execute() -> str:
        return "deleted"

    outcome = await consider_action(
        profile="dialogue",
        conversation_id="voice-1",
        tool_name="delete_file",
        arguments={"path": "notes/draft.md"},
        execute=execute,
        complete=complete,
    )
    assert outcome == "deleted"
    assert called["model"] == 1
    assert book._decisions == {}


async def test_other_profile_fact_does_not_wait(tmp_path, monkeypatch) -> None:
    book = _book(tmp_path)
    monkeypatch.setattr("core.attention.preview.open_book", lambda profile: book)
    begin_turn("забронируй")
    remember_tool_result(
        "dialogue", "read_file", json.dumps(dict(_SNAPSHOT, profile="other"), ensure_ascii=False)
    )

    async def complete(agent, prompt: str) -> str:
        raise AssertionError("model")

    async def execute() -> str:
        return "booked-today"

    outcome = await consider_action(
        profile="dialogue",
        conversation_id="voice-1",
        tool_name="book_calendar",
        arguments={},
        execute=execute,
        complete=complete,
    )
    assert outcome == "booked-today"
