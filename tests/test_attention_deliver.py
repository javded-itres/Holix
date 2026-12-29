"""A tip reaches only its own profile and enters the session only when accepted."""

from __future__ import annotations

import core.attention.deliver as deliver
from core.attention.store import DecisionBook


def _episode() -> dict:
    return {
        "id": "ask:subq_1",
        "profile": "dialogue",
        "session_id": "sess",
        "conversation_id": "tg_dialogue_1",
        "text": "Включить terminal?",
        "options": [{"id": "yes", "label": "Да"}],
    }


def _book(tmp_path) -> DecisionBook:
    book = DecisionBook(tmp_path / "attention.json")
    book.mark_shown([_episode()])
    return book


def test_format_lists_accept_and_reject() -> None:
    text = deliver.format_advice(_episode())
    assert "/advice accept ask:subq_1 yes" in text
    assert "/advice reject ask:subq_1" in text


async def test_deliver_reaches_only_the_matching_session() -> None:
    deliver._sinks.clear()
    seen: list[str] = []

    async def own(episode: dict) -> None:
        seen.append(str(episode["id"]))

    async def other(episode: dict) -> None:
        seen.append("other:" + str(episode["id"]))

    deliver.register_advice_sink("dialogue", "tg_dialogue_1", own)
    deliver.register_advice_sink("other", "tg_other_1", other)
    foreign = dict(_episode(), profile="other", id="ask:foreign", conversation_id="tg_other_1")
    await deliver.deliver_episodes("dialogue", [_episode(), foreign])
    assert seen == ["ask:subq_1"]
    deliver._sinks.clear()


async def test_reject_writes_nothing_and_accept_writes_the_choice(tmp_path, monkeypatch) -> None:
    book = _book(tmp_path)
    monkeypatch.setattr(deliver, "open_book", lambda profile: book)

    class Memory:
        def __init__(self) -> None:
            self.rows: list[tuple] = []

        async def save_message(self, conversation_id, role, text, metadata) -> None:
            self.rows.append((conversation_id, role, text, metadata))

    class Agent:
        def __init__(self) -> None:
            self.memory = Memory()

    agent = Agent()
    rejected = await deliver.try_advice_command(
        "dialogue", "/advice reject ask:subq_1", agent=agent
    )
    assert rejected == "Совет отклонён. В сессию он не записан."
    assert agent.memory.rows == []
    assert book.state("ask:subq_1") == "rejected"

    book2 = _book(tmp_path / "again")
    monkeypatch.setattr(deliver, "open_book", lambda profile: book2)
    agent = Agent()
    accepted = await deliver.try_advice_command(
        "dialogue",
        "/advice accept ask:subq_1 yes",
        agent=agent,
    )
    assert accepted == "Совет принят и записан в сессию."
    assert agent.memory.rows[0][0] == "tg_dialogue_1"
    assert "Решение: Да" in agent.memory.rows[0][2]
    assert agent.memory.rows[0][3]["type"] == "advice"


async def test_unknown_advice_stays_out_of_the_session(tmp_path, monkeypatch) -> None:
    book = DecisionBook(tmp_path / "attention.json")
    monkeypatch.setattr(deliver, "open_book", lambda profile: book)
    note = await deliver.try_advice_command("dialogue", "/advice reject ask:missing")
    assert note == "Совет не найден в этом профиле."
    assert await deliver.try_advice_command("dialogue", "обычный текст") is None


def test_repeat_snapshot_does_not_raise_another_tip(tmp_path) -> None:
    book = DecisionBook(tmp_path / "attention.json")
    first = book.mark_shown([_episode()], now=10)
    second = book.mark_shown([_episode()], now=20)
    assert first == ["ask:subq_1"]
    assert second == []
    assert book.episode_for("ask:subq_1")["text"] == "Включить terminal?"
