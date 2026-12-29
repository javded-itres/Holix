"""Activity feed over the voice socket: sub-agents, background tasks, processes."""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import api.routers.voice_live as voice_live
import pytest


class _Ws:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send_json(self, payload: dict) -> None:
        self.sent.append(payload)


class _Handle:
    name = "researcher-a1"
    agent_type = "researcher"
    status = SimpleNamespace(value="running")
    task_preview = "Собрать конкурентов"
    steps_taken = 7
    max_steps = 150
    current_activity = "Читаю сайт"
    last_tool = "web_fetch"
    awaiting_user = False

    def to_status_dict(self, *, include_activity: bool = True, include_result: bool = True):
        del include_result
        return {
            "name": self.name,
            "status": "running",
            "agent_type": self.agent_type,
            "task_preview": self.task_preview,
            "elapsed_ms": 42000,
            "steps_taken": self.steps_taken,
            "max_steps": self.max_steps,
            "current_activity": self.current_activity,
            "last_tool": self.last_tool,
            "running": True,
            "activity_log": [
                {"ts": time.time(), "kind": "tool", "message": f"step {i}"} for i in range(20)
            ]
            if include_activity
            else [],
        }


class _Manager:
    def __init__(self) -> None:
        self.terminated: list[str] = []

    def list_active(self):
        return [_Handle()]

    async def terminate(self, name: str) -> bool:
        self.terminated.append(name)
        return True


class _Tasks:
    def __init__(self) -> None:
        self.stopped: list[str] = []

    def snapshot(self, *, profile: str, conversation_id: str):
        return [
            {
                "task_id": "task_ab12",
                "description": "Сборка проекта",
                "command": "npm run build",
                "status": "running",
                "exit_code": None,
                "output": "vite building…",
                "age_seconds": 95,
            }
        ]

    async def stop(self, task_id: str) -> str:
        self.stopped.append(task_id)
        return f"Stopping background task {task_id}."


class _Record:
    process_id = "bp_1"
    label = "dev server"
    command = "npm run dev"
    pid = 4412
    started_at = time.time() - 130
    log_path = "/tmp/dev.log"

    def is_running(self) -> bool:
        return True


class _Processes:
    def __init__(self) -> None:
        self.stopped: list[str] = []

    def list_for_scope(self, *, profile: str, conversation_id: str):
        return [_Record()]

    async def stop(self, process_id: str):
        self.stopped.append(process_id)
        return _Record()


def _session(manager: _Manager) -> SimpleNamespace:
    agent = SimpleNamespace(subagents=manager)
    return SimpleNamespace(hooks=SimpleNamespace(_agent=agent), conversation_id="voice-a")


@pytest.fixture()
def activity(monkeypatch):
    manager, tasks, processes = _Manager(), _Tasks(), _Processes()
    monkeypatch.setattr("core.runtime.agent_tasks.get_agent_task_registry", lambda: tasks)
    monkeypatch.setattr(
        "core.runtime.background_process.get_background_process_registry",
        lambda profile=None: processes,
    )
    monkeypatch.setattr(
        "core.runtime.background_process_health.tail_log_file",
        lambda path, max_lines=12: "VITE ready",
    )
    return manager, tasks, processes


@pytest.mark.asyncio
async def test_monitor_lists_subagents_tasks_and_processes(activity) -> None:
    manager, _tasks, _processes = activity
    ws = _Ws()

    await voice_live._handle_monitor(
        ws, _session(manager), "dialogue", {"op": "list"}, lock=asyncio.Lock()
    )

    msg = ws.sent[-1]
    assert msg["type"] == "monitor" and msg["op"] == "list"
    rows = msg["rows"]
    assert rows["subagents"][0]["name"] == "researcher-a1"
    assert rows["subagents"][0]["awaiting_user"] is False
    assert len(rows["subagents"][0]["activity_log"]) == 12  # tail only
    assert rows["tasks"][0]["task_id"] == "task_ab12"
    assert rows["processes"][0]["id"] == "bp_1"
    assert rows["processes"][0]["running"] is True
    assert rows["processes"][0]["log"] == "VITE ready"


@pytest.mark.asyncio
async def test_monitor_stops_each_kind(activity) -> None:
    manager, tasks, processes = activity
    ws = _Ws()
    lock = asyncio.Lock()

    await voice_live._handle_monitor(
        ws,
        _session(manager),
        "dialogue",
        {"op": "stop", "kind": "subagent", "id": "researcher-a1"},
        lock=lock,
    )
    assert ws.sent[-1]["ok"] is True
    assert manager.terminated == ["researcher-a1"]

    await voice_live._handle_monitor(
        ws,
        _session(manager),
        "dialogue",
        {"op": "stop", "kind": "task", "id": "task_ab12"},
        lock=lock,
    )
    assert ws.sent[-1]["ok"] is True
    assert tasks.stopped == ["task_ab12"]

    await voice_live._handle_monitor(
        ws,
        _session(manager),
        "dialogue",
        {"op": "stop", "kind": "process", "id": "bp_1"},
        lock=lock,
    )
    assert ws.sent[-1]["ok"] is True
    assert processes.stopped == ["bp_1"]


@pytest.mark.asyncio
async def test_monitor_rejects_unknown_kind(activity) -> None:
    manager, _tasks, _processes = activity
    ws = _Ws()

    await voice_live._handle_monitor(
        ws,
        _session(manager),
        "dialogue",
        {"op": "stop", "kind": "wat", "id": "x"},
        lock=asyncio.Lock(),
    )

    msg = ws.sent[-1]
    assert msg["op"] == "stop" and msg["ok"] is False
    assert "тип" in msg["text"].lower()
