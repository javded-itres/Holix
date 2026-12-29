"""Pinned session checklist over the voice socket."""

from __future__ import annotations

import asyncio

import api.routers.voice_live as voice_live
import pytest


class _Ws:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send_json(self, payload: dict) -> None:
        self.sent.append(payload)


class _Session:
    def __init__(self, conversation_id: str = "voice-1") -> None:
        self.conversation_id = conversation_id


@pytest.mark.asyncio
async def test_todos_get_returns_the_session_checklist(monkeypatch) -> None:
    seen: dict = {}

    def fake_get(profile: str, conversation_id: str) -> list[dict]:
        seen.update(profile=profile, conversation_id=conversation_id)
        return [
            {"id": "1", "content": "Найти план", "status": "completed"},
            {"id": "2", "content": "Собрать патч", "status": "in_progress"},
        ]

    monkeypatch.setattr("core.runtime.todo_list.get_todos", fake_get)
    ws = _Ws()

    await voice_live._handle_todos(
        ws,
        _Session(),
        "dialogue",
        {"op": "get", "conversation_id": "voice-42"},
        lock=asyncio.Lock(),
    )

    assert seen == {"profile": "dialogue", "conversation_id": "voice-42"}
    msg = ws.sent[-1]
    assert msg["type"] == "todos" and msg["op"] == "info"
    assert msg["conversation_id"] == "voice-42"
    assert [row["status"] for row in msg["items"]] == ["completed", "in_progress"]


@pytest.mark.asyncio
async def test_todos_get_falls_back_to_the_socket_conversation(monkeypatch) -> None:
    seen: dict = {}
    monkeypatch.setattr(
        "core.runtime.todo_list.get_todos",
        lambda profile, conversation_id: seen.update(cid=conversation_id) or [],
    )
    ws = _Ws()

    await voice_live._handle_todos(ws, _Session("voice-7"), "dialogue", {}, lock=asyncio.Lock())

    assert seen["cid"] == "voice-7"
    assert ws.sent[-1]["items"] == []


@pytest.mark.asyncio
async def test_todos_get_survives_a_broken_store(monkeypatch) -> None:
    def boom(profile: str, conversation_id: str) -> list:
        raise RuntimeError("db is down")

    monkeypatch.setattr("core.runtime.todo_list.get_todos", boom)
    ws = _Ws()

    await voice_live._handle_todos(ws, _Session(), "dialogue", {"op": "get"}, lock=asyncio.Lock())

    assert ws.sent[-1] == {
        "type": "todos",
        "op": "info",
        "conversation_id": "voice-1",
        "items": [],
    }
