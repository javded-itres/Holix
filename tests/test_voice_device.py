"""The dialogue app can place a call while a live turn is open."""

from __future__ import annotations

import asyncio

import pytest
from core.tools.device_action import DeviceActionTool
from core.voice.live import LiveVoiceSession
from core.voice.session_scope import bind_voice_session, reset_voice_session

from tests.test_voice_live import ScriptHooks


@pytest.mark.asyncio
async def test_device_action_reaches_the_connected_app() -> None:
    session = LiveVoiceSession(ScriptHooks(["ок"]))
    token = bind_voice_session(session)

    async def answer() -> None:
        async for event in session.events():
            if event.type == "device":
                assert event.text == "call"
                session.resolve_device(event.tool_id, True, "Набрал +79990000000")
                return

    task = asyncio.create_task(answer())
    await asyncio.sleep(0.05)
    try:
        text = await DeviceActionTool().execute(action="call", number="+79990000000")
    finally:
        reset_voice_session(token)
        session.close()
    await task
    assert text == "Набрал +79990000000"


@pytest.mark.asyncio
async def test_calendar_action_reaches_the_connected_app() -> None:
    session = LiveVoiceSession(ScriptHooks(["ок"]))
    token = bind_voice_session(session)

    async def answer() -> None:
        async for event in session.events():
            if event.type == "device":
                assert event.text == "calendar"
                assert '"op": "list"' in event.tool_args
                session.resolve_device(event.tool_id, True, "Событий нет.")
                return

    task = asyncio.create_task(answer())
    await asyncio.sleep(0.05)
    try:
        text = await DeviceActionTool().execute(action="calendar", op="list", text="14")
    finally:
        reset_voice_session(token)
        session.close()
    await task
    assert text == "Событий нет."


@pytest.mark.asyncio
async def test_file_search_reaches_the_phone() -> None:
    session = LiveVoiceSession(ScriptHooks(["ок"]))
    token = bind_voice_session(session)

    async def answer() -> None:
        async for event in session.events():
            if event.type == "device":
                assert event.text == "files"
                assert '"op": "search"' in event.tool_args
                assert '"query": "чертёж"' in event.tool_args
                session.resolve_device(event.tool_id, True, "file notes/чертёж.txt")
                return

    task = asyncio.create_task(answer())
    await asyncio.sleep(0.05)
    try:
        text = await DeviceActionTool().execute(
            action="files",
            op="search",
            path="/phone/docs",
            query="чертёж",
        )
    finally:
        reset_voice_session(token)
        session.close()
    await task
    assert text == "file notes/чертёж.txt"


def test_files_ops_include_search_on_the_device() -> None:
    tool = DeviceActionTool()
    ops = tool.parameters["properties"]["op"]["enum"]
    assert "search" in ops
    assert "preview" in ops
    assert "open" in ops
    assert "not uploaded" in tool.description


@pytest.mark.asyncio
async def test_device_action_rejects_an_unknown_action() -> None:
    text = await DeviceActionTool().execute(action="inbox")
    assert "Неизвестное" in text


@pytest.mark.asyncio
async def test_device_action_without_a_dialogue_explains_why() -> None:
    text = await DeviceActionTool().execute(action="camera")
    assert "приложении Holix" in text
