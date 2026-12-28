"""Parallel dialogues of one profile must not see each other's events.

The gateway keeps a single agent per profile. Two desktop tabs each get their
own voice session, but they share that agent, so a second ``begin_run``
overwrites the run correlation while the first run is still in flight.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from core.agent import HolixAgent
from core.agent_events import AgentEventBus, ToolCallStartEvent
from core.plan_review.review_events import PlanReviewRequestEvent
from core.voice.hooks import AgentVoiceHooks
from core.voice.live import LiveVoiceSession


def _bare_agent() -> HolixAgent:
    """An agent with just the run-scope state ``stamp_event`` needs."""
    agent = HolixAgent.__new__(HolixAgent)
    agent._event_context = None
    agent._final_response_emitted = False
    return agent


def test_stamp_event_keeps_the_conversation_of_an_inflight_run() -> None:
    agent = _bare_agent()
    agent.begin_run("voice-a")
    # Tab B starts while run A has a tool still in flight.
    agent.begin_run("voice-b")

    event = ToolCallStartEvent(tool_name="read_file", conversation_id="voice-a")
    agent.stamp_event(event)

    assert event.conversation_id == "voice-a"
    # B's run id would be a lie, so the event stays uncorrelated instead.
    assert event.run_id == ""


def test_stamp_event_fills_the_active_run_when_producer_is_silent() -> None:
    agent = _bare_agent()
    run_id = agent.begin_run("voice-a")

    event = ToolCallStartEvent(tool_name="read_file")
    agent.stamp_event(event)

    assert event.conversation_id == "voice-a"
    assert event.run_id == run_id


def test_stamp_event_without_a_run_leaves_the_event_alone() -> None:
    agent = _bare_agent()

    event = ToolCallStartEvent(tool_name="read_file", conversation_id="voice-a")
    agent.stamp_event(event)

    assert event.conversation_id == "voice-a"
    assert event.run_id == ""


@pytest.mark.asyncio
async def test_parallel_voice_tabs_do_not_share_plan_approvals() -> None:
    bus = AgentEventBus()
    agent = SimpleNamespace(events=bus)
    tab_a = LiveVoiceSession(
        AgentVoiceHooks(agent, profile="default", confirm_tools=True),
        conversation_id="voice-a",
    )
    tab_b = LiveVoiceSession(
        AgentVoiceHooks(agent, profile="default", confirm_tools=True),
        conversation_id="voice-b",
    )
    try:
        bus.emit(
            PlanReviewRequestEvent(
                review_id="plan_review_1_voice-a",
                rendered_markdown="План для A",
                conversation_id="voice-a",
            )
        )
        assert tab_a._events.get_nowait().type == "plan"
        assert tab_b._events.empty()
        assert not tab_b._pending_plans
    finally:
        tab_a.close()
        tab_b.close()


@pytest.mark.asyncio
async def test_parallel_voice_tabs_do_not_share_tool_confirmations() -> None:
    from core.security.confirmation_events import ConfirmationRequestEvent

    bus = AgentEventBus()
    agent = SimpleNamespace(events=bus)
    tab_a = LiveVoiceSession(
        AgentVoiceHooks(agent, profile="default", confirm_tools=True),
        conversation_id="voice-a",
    )
    tab_b = LiveVoiceSession(
        AgentVoiceHooks(agent, profile="default", confirm_tools=True),
        conversation_id="voice-b",
    )
    try:
        bus.emit(
            ConfirmationRequestEvent(
                confirmation_id="confirm-1",
                tool_name="terminal",
                reason="rm -rf build",
                conversation_id="voice-a",
                metadata={"voice_ui": True},
            )
        )
        assert tab_a._events.get_nowait().type == "tool"
        assert tab_b._events.empty()
        assert not tab_b._pending_tools
    finally:
        tab_a.close()
        tab_b.close()


@pytest.mark.asyncio
async def test_run_holix_bridge_forwards_only_its_own_conversation() -> None:
    """The bus bridge is what fed a foreign tool card into the other tab."""
    from core.graph.builder import _stream_graph_with_bus_bridge

    bus = AgentEventBus()
    agent = SimpleNamespace(events=bus)
    queue = bus.subscribe_queue(maxsize=64)
    leaked: list[str] = []

    async def graph(_state: object, _config: object) -> dict:
        bus.emit(
            ToolCallStartEvent(
                tool_name="read_file",
                tool_id="call-a",
                conversation_id="voice-a",
            )
        )
        leaked.append("done")
        return {"final_response": ""}

    try:
        result_holder: dict = {}
        seen = [
            event
            async for event in _stream_graph_with_bus_bridge(
                SimpleNamespace(ainvoke=graph),
                {},
                {},
                agent=agent,
                bus_queue=queue,
                conversation_id="voice-b",
                result_holder=result_holder,
            )
        ]
        assert seen == []
        assert leaked == ["done"]
    finally:
        bus.unsubscribe_queue(queue)
