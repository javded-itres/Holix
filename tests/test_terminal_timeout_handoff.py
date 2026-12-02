"""A foreground timeout keeps the command running as a background task."""

from __future__ import annotations

import sys

import pytest
from core.platform_compat import IS_POSIX
from core.runtime.agent_tasks import get_agent_task_registry
from core.runtime.pty_session import reset_pty_sessions, run_in_pty
from core.tools.execution_context import conversation_scope, reset_conversation_scope


def _task_id(message: str) -> str:
    return message.split("id=", 1)[1].split(" ", 1)[0]


async def _wait_done(task_id: str):
    import asyncio

    registry = get_agent_task_registry()
    for _ in range(50):
        task = registry.get(task_id)
        if task is not None and not task.is_running():
            return task
        await asyncio.sleep(0.1)
    raise AssertionError(f"{task_id} still running")


@pytest.mark.asyncio
async def test_subprocess_timeout_becomes_a_background_task(monkeypatch) -> None:
    from core.tools import terminal as terminal_mod
    from core.tools.terminal import TerminalTool

    from config import settings

    monkeypatch.setattr(settings, "enable_terminal_tool", True)
    monkeypatch.setattr(terminal_mod.settings, "enable_terminal_tool", True)
    monkeypatch.setattr(terminal_mod, "terminal_whitelist_enabled", lambda: False)
    token = conversation_scope("timeout-handoff")
    tool = TerminalTool()
    try:
        result = await tool.execute(
            command=f"{sys.executable} -c \"import time; time.sleep(1.2); print('still-here')\"",
            timeout=1,
        )
        assert "still running" in result
        assert result.startswith("Background task started:")
        task_id = _task_id(result)
        finished = await _wait_done(task_id)
        assert finished.status == "completed"
        assert "still-here" in finished.output
    finally:
        reset_conversation_scope(token)
        get_agent_task_registry().clear()


@pytest.mark.asyncio
@pytest.mark.skipif(not IS_POSIX, reason="PTY is POSIX-only")
async def test_pty_timeout_keeps_the_shell(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("HOLIX_PTY", "1")
    reset_pty_sessions()
    token = conversation_scope("pty-handoff")
    try:
        first = await run_in_pty(
            "sleep 1.2; printf 'pty-done'",
            timeout=0.4,
            cwd=str(tmp_path),
            workspace_root=str(tmp_path),
            jail_enabled=False,
            profile="default",
            conversation_id="pty-handoff",
        )
        assert "still running" in first
        task_id = _task_id(first)
        busy = await run_in_pty(
            "printf busy",
            timeout=2,
            cwd=str(tmp_path),
            workspace_root=str(tmp_path),
            jail_enabled=False,
            profile="default",
            conversation_id="pty-handoff",
        )
        assert task_id in busy
        finished = await _wait_done(task_id)
        assert finished.status == "completed"
        assert "pty-done" in finished.output
        again = await run_in_pty(
            "printf after",
            timeout=5,
            cwd=str(tmp_path),
            workspace_root=str(tmp_path),
            jail_enabled=False,
            profile="default",
            conversation_id="pty-handoff",
        )
        assert "after" in again
    finally:
        reset_conversation_scope(token)
        reset_pty_sessions()
        registry = get_agent_task_registry()
        for task in list(registry.list_for(profile="default", conversation_id="pty-handoff")):
            if task.is_running():
                await registry.stop(task.task_id)
        registry.clear()
