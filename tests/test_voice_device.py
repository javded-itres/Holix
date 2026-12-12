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
async def test_device_action_without_a_dialogue_explains_why() -> None:
    text = await DeviceActionTool().execute(action="camera")
    assert "приложении Holix" in text
