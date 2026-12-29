"""SSE must carry a sub-agent ask_user question to the dialogue."""

from __future__ import annotations

import json
from unittest.mock import MagicMock

import pytest


@pytest.mark.asyncio
async def test_stream_emits_ask_frame() -> None:
    from core.loop_streaming import StreamingAgentLoop
    from core.subagents.interaction_events import SubAgentQuestionEvent

    async def fake_run(*_args, **_kwargs):
        yield SubAgentQuestionEvent(
            request_id="subq_1",
            subagent_name="coder",
            question="Включить terminal?",
            context="нет shell",
            questions=[{"id": "q", "prompt": "Включить terminal?"}],
            conversation_id="subagent:voice-1:coder",
        )

    loop = StreamingAgentLoop(MagicMock())
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("core.loop_streaming.run_holix", fake_run)
        chunks = [item async for item in loop.run_conversation_stream("hi", "voice-1")]

    payload = json.loads(chunks[0].removeprefix("data:").strip())
    assert payload["type"] == "ask"
    assert payload["id"] == "subq_1"
    assert "terminal" in payload["text"]
    args = json.loads(payload["args"])
    assert args["subagent"] == "coder"
    assert args["questions"][0]["prompt"].startswith("Включить")
