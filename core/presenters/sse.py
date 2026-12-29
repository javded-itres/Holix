"""Hermes-compatible SSE event formatting (pure strings, no FastAPI)."""

from __future__ import annotations

import json
from typing import Any


def sse_data(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload)}\n\n"


def sse_named(event: str, payload: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload)}\n\n"


def assistant_delta(content: str) -> str:
    return sse_data({"type": "assistant.delta", "content": content})


def tool_started(tool: str, *, call_id: str | None = None) -> str:
    payload: dict[str, Any] = {"type": "tool.started", "tool": tool}
    if call_id:
        payload["call_id"] = call_id
    return sse_data(payload)


def tool_completed(tool: str, *, result_preview: str = "") -> str:
    return sse_data(
        {
            "type": "tool.completed",
            "tool": tool,
            "result": result_preview[:200],
        }
    )


def hermes_tool_progress(tool: str) -> str:
    return sse_named("hermes.tool.progress", {"tool": tool, "status": "started"})


def run_completed(**extra: Any) -> str:
    return sse_data({"type": "run.completed", **extra})


def ask_user_prompt(event: Any) -> str:
    """One sub-agent question, shaped like the voice ``ask`` frame."""
    questions = list(getattr(event, "questions", None) or [])
    return sse_data(
        {
            "type": "ask",
            "id": str(getattr(event, "request_id", "") or ""),
            "text": str(getattr(event, "question", "") or ""),
            "name": str(getattr(event, "subagent_name", "") or "") or "ask_user",
            "args": json.dumps(
                {
                    "reason": str(getattr(event, "context", "") or ""),
                    "questions": questions,
                    "subagent": str(getattr(event, "subagent_name", "") or ""),
                },
                ensure_ascii=False,
            ),
        }
    )
