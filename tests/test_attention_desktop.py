"""Desktop facts stay in the profile and out of the session until a tip is accepted."""

from __future__ import annotations

import pytest
from core.attention.desktop_facts import (
    note_desktop_facts,
    observation,
    outside_edit_preview,
    reset_observations,
)
from core.attention.feed import build_episodes
from core.attention.preview import begin_turn, consider_action
from core.attention.store import DecisionBook


@pytest.fixture(autouse=True)
def _clean_observations():
    reset_observations()
    yield
    reset_observations()


def _pin(tmp_path, monkeypatch):
    root = tmp_path / "pin"
    root.mkdir()
    target = root / "draft.md"
    target.write_text("черновик", encoding="utf-8")
    monkeypatch.setattr(
        "core.attention.desktop_facts.pinned_directories",
        lambda profile: [str(root)] if profile == "dialogue" else [],
    )
    monkeypatch.setattr(
        "core.attention.collect.open_book",
        lambda profile: DecisionBook(tmp_path / "unused-attention.json"),
    )
    return target


def test_frontmost_app_does_not_become_a_tip() -> None:
    note_desktop_facts("dialogue", app="Safari", title="Входящие")
    assert observation("dialogue")["app"] == "Safari"
    assert observation("other")["paths"] == []
    assert build_episodes("dialogue") == []


def test_file_outside_the_pin_is_dropped(tmp_path, monkeypatch) -> None:
    _pin(tmp_path, monkeypatch)
    outsider = tmp_path / "other" / "draft.md"
    outsider.parent.mkdir()
    outsider.write_text("x", encoding="utf-8")
    note_desktop_facts("dialogue", paths=[str(outsider)])
    assert observation("dialogue")["paths"] == []


def test_outside_edit_names_the_pinned_file(tmp_path, monkeypatch) -> None:
    target = _pin(tmp_path, monkeypatch)
    note_desktop_facts("dialogue", paths=[str(target)])
    review = outside_edit_preview("dialogue", "write_file", {"path": "notes/draft.md"})
    assert review is not None
    assert "draft.md" in review["cost"]
    assert [item["id"] for item in review["options"]] == ["wait", "today"]
    assert outside_edit_preview("other", "write_file", {"path": str(target)}) is None


def test_locked_screen_drops_facts(tmp_path, monkeypatch) -> None:
    target = _pin(tmp_path, monkeypatch)
    note_desktop_facts("dialogue", app="Xcode", paths=[str(target)])
    note_desktop_facts("dialogue", locked=True)
    assert observation("dialogue")["paths"] == []
    assert observation("dialogue")["app"] == ""


def test_filename_is_added_to_a_tip_that_already_mentions_it(tmp_path, monkeypatch) -> None:
    target = _pin(tmp_path, monkeypatch)
    book = DecisionBook(tmp_path / "attention.json")
    book.set_enabled(True)
    book.mark_shown(
        [
            {
                "id": "preview:draft",
                "profile": "dialogue",
                "session_id": "voice",
                "conversation_id": "voice",
                "kind": "preview",
                "text": "Правка draft.md затрёт длинный блок.",
                "options": [{"id": "today", "label": "Всё равно записать"}],
            }
        ]
    )
    monkeypatch.setattr("core.attention.collect.open_book", lambda profile: book)
    note_desktop_facts("dialogue", paths=[str(target)])
    text = book.episode_for("preview:draft")["text"]
    assert "Снаружи изменён файл «draft.md»." in text
    note_desktop_facts("dialogue", paths=[str(target)])
    assert book.episode_for("preview:draft")["text"].count("Снаружи изменён") == 1


async def test_waiting_does_not_write_and_reject_still_writes_the_file(
    tmp_path, monkeypatch
) -> None:
    target = _pin(tmp_path, monkeypatch)
    book = DecisionBook(tmp_path / "attention.json")
    book.set_enabled(True)
    monkeypatch.setattr("core.attention.preview.open_book", lambda profile: book)
    note_desktop_facts("dialogue", paths=[str(target)])
    begin_turn("поправь draft.md")
    ran: list[str] = []

    async def execute() -> str:
        ran.append("wrote")
        return "wrote"

    async def wait(episode: dict) -> tuple[str, str]:
        book.apply(episode, "accept", "wait")
        return "accept", "wait"

    held = await consider_action(
        profile="dialogue",
        conversation_id="voice",
        tool_name="write_file",
        arguments={"path": str(target), "content": "x" * 1300},
        execute=execute,
        settle=wait,
    )
    assert ran == []
    assert "Подождать" in held

    note_desktop_facts("dialogue", paths=[str(target)])

    async def reject(episode: dict) -> tuple[str, str]:
        book2.apply(episode, "reject", "")
        return "reject", ""

    book2 = DecisionBook(tmp_path / "again.json")
    book2.set_enabled(True)
    monkeypatch.setattr("core.attention.preview.open_book", lambda profile: book2)
    done = await consider_action(
        profile="dialogue",
        conversation_id="voice-2",
        tool_name="write_file",
        arguments={"path": str(target), "content": "y" * 1300},
        execute=execute,
        settle=reject,
    )
    assert done == "wrote"
    assert ran == ["wrote"]
    assert book2.state(next(iter(book2._decisions))) == "rejected"
