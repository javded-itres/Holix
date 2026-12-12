"""The dialogue page shows allow or deny only when the core asks."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from core.agent_events import AgentEventBus, AssistantDeltaEvent
from core.security.confirmation import (
    ActionGuard,
    ConfirmationChoice,
    RiskLevel,
    reset_voice_tool_confirm,
    voice_tool_confirm_scope,
    voice_tools_need_approval,
)
from core.security.confirmation_events import ConfirmationRequestEvent
from core.voice.hooks import AgentVoiceHooks
from core.voice.live import LiveVoiceSession


class _Tool:
    risk_level = "low"
    require_user_confirmation = False

    async def execute(self) -> str:
        return "ok"


class _GuardedTool:
    risk_level = "low"
    require_user_confirmation = True

    async def execute(self) -> str:
        return "sent"


@pytest.mark.asyncio
async def test_voice_scope_keeps_the_core_policy() -> None:
    bus = AgentEventBus()
    seen: list[object] = []
    bus.subscribe(seen.append)
    guard = ActionGuard(event_bus=bus, auto_allow_threshold=RiskLevel.HIGH, interactive=True)

    async def run(tool: object) -> str:
        return await guard.check_and_execute(
            "list_directory",
            tool,
            {"path": "."},
            tool.execute,  # type: ignore[attr-defined]
            "voice-default",
        )

    token = voice_tool_confirm_scope(True)
    try:
        assert await run(_Tool()) == "ok"
        assert not any(isinstance(event, ConfirmationRequestEvent) for event in seen)

        task = asyncio.create_task(run(_GuardedTool()))
        event = None
        for _ in range(20):
            await asyncio.sleep(0)
            event = next(
                (item for item in seen if isinstance(item, ConfirmationRequestEvent)), None
            )
            if event is not None:
                break
        assert event is not None
        assert event.metadata.get("voice_ui") is True
        assert event.tool_name == "list_directory"
        assert guard.resolve_confirmation(event.confirmation_id, ConfirmationChoice.DENY)
        assert "denied" in (await task).lower()
    finally:
        reset_voice_tool_confirm(token)


@pytest.mark.asyncio
async def test_dialogue_page_receives_the_tool_and_can_allow_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bus = AgentEventBus()
    hooks = AgentVoiceHooks(SimpleNamespace(events=bus), profile="default", confirm_tools=True)
    session = LiveVoiceSession(hooks, conversation_id="voice-default")
    guard = ActionGuard(event_bus=bus, interactive=True)
    monkeypatch.setattr("core.security.confirmation.get_action_guard", lambda profile=None: guard)
    token = voice_tool_confirm_scope(True)

    async def execute(path: str = "") -> str:
        return "listed " + path

    try:
        safe = await guard.check_and_execute(
            "list_directory",
            _Tool(),
            {"path": "/tmp"},
            execute,
            "voice-default",
        )
        assert safe == "listed /tmp"
        assert session._events.empty()

        task = asyncio.create_task(
            guard.check_and_execute(
                "list_directory",
                _GuardedTool(),
                {"path": "/tmp"},
                execute,
                "voice-default",
            )
        )
        event = None
        for _ in range(20):
            try:
                event = session._events.get_nowait()
            except asyncio.QueueEmpty:
                await asyncio.sleep(0)
                continue
            if event.type == "tool":
                break
        assert event is not None and event.type == "tool"
        assert event.tool_name == "list_directory"
        assert "path:" in event.tool_args
        assert session.decide_tool(event.tool_id, True)
        assert await task == "listed /tmp"
    finally:
        reset_voice_tool_confirm(token)
        session.close()


@pytest.mark.asyncio
async def test_voice_reply_routes_a_real_confirmation(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, bool] = {}

    async def fake_run(*args: object, **kwargs: object):
        del args, kwargs
        seen["ask"] = voice_tools_need_approval()
        yield AssistantDeltaEvent(content="Да.")

    monkeypatch.setattr("core.runtime.executor.run_holix", fake_run)
    hooks = AgentVoiceHooks(object(), profile="default", confirm_tools=True)
    pieces = [piece async for piece in hooks.reply("привет", "voice-default", asyncio.Event())]
    assert seen["ask"] is True
    from core.voice.live import VoiceCue

    assert [piece for piece in pieces if not isinstance(piece, VoiceCue)] == ["Да."]
    assert any(isinstance(piece, VoiceCue) and piece.kind == "mode" for piece in pieces)
    assert voice_tools_need_approval() is False
