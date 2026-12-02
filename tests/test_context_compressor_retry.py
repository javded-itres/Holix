"""Compression retries a short summary and drops standing goal reminders."""

from __future__ import annotations

import pytest
from core.context.compressor import ContextCompressor, strip_goal_loops


class _Message:
    def __init__(self, content: str) -> None:
        self.content = content


class _Choice:
    def __init__(self, content: str) -> None:
        self.message = _Message(content)


class _Response:
    def __init__(self, content: str) -> None:
        self.choices = [_Choice(content)]


class _Completions:
    def __init__(self, script: list[object]) -> None:
        self.script = list(script)
        self.prompts: list[str] = []

    async def create(self, **kwargs):
        self.prompts.append(kwargs["messages"][0]["content"])
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return _Response(str(item))


class _Client:
    def __init__(self, script: list[object]) -> None:
        self.completions = _Completions(script)
        self.chat = self


def _compressor(script: list[object]) -> ContextCompressor:
    client = _Client(script)
    compressor = ContextCompressor(client, model="test")  # type: ignore[arg-type]
    compressor._client_under_test = client  # type: ignore[attr-defined]
    return compressor


def test_strip_goal_loops_drops_reminder_lines() -> None:
    text = "Continue the session goal. Do not ask.\n- **Goal**: ship the fix"
    assert strip_goal_loops(text) == "- **Goal**: ship the fix"


@pytest.mark.asyncio
async def test_summary_strips_goal_reminder_without_a_second_call() -> None:
    compressor = _compressor(
        ["Continue the session goal. Objective: ship\n- **Decision**: keep the branch"]
    )
    summary = await compressor._generate_summary("user: ship it")
    assert "Continue the session goal" not in summary
    assert "keep the branch" in summary
    assert len(compressor._client_under_test.completions.prompts) == 1  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_summary_retries_when_the_first_call_fails() -> None:
    compressor = _compressor([RuntimeError("down"), "- **Goal**: retry"])
    summary = await compressor._generate_summary("user: hello " * 50)
    assert summary == "- **Goal**: retry"
    assert len(compressor._client_under_test.completions.prompts) == 2  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_long_summary_is_rewritten_shorter() -> None:
    compressor = _compressor(["x" * 1801, "- **Goal**: short"])
    summary = await compressor._generate_summary("user: long")
    assert summary == "- **Goal**: short"


@pytest.mark.asyncio
async def test_both_calls_fail_uses_extract() -> None:
    compressor = _compressor([RuntimeError("one"), RuntimeError("two")])
    summary = await compressor._generate_summary("user: keep this fact")
    assert "Auto-extracted" in summary
    assert "keep this fact" in summary
