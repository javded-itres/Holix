"""Desktop Reflexion settings over the voice socket."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import api.routers.voice_live as voice_live
import pytest
from cli.core import ProfileManager
from core.di.runtime_config import HolixRuntimeConfig


@pytest.fixture
def holix_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HOLIX_HOME", str(tmp_path))
    monkeypatch.setenv("HOLIX_ENV", "development")
    monkeypatch.chdir(tmp_path)
    return tmp_path


class _Ws:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send_json(self, payload: dict) -> None:
        self.sent.append(payload)


@pytest.mark.asyncio
async def test_reflexion_get_and_save(holix_home, monkeypatch: pytest.MonkeyPatch) -> None:
    ProfileManager().create_profile("dialogue", inherit_global=False)
    rt = HolixRuntimeConfig.from_settings().with_overrides(
        enable_self_refinement=False,
        max_refinement_iterations=2,
        profile_name="dialogue",
    )
    agent = SimpleNamespace(config=rt)
    monkeypatch.setattr(
        "core.runtime.agent_sessions.get_agent_session",
        lambda profile: agent,
    )
    ws = _Ws()

    await voice_live._handle_reflexion(ws, "dialogue", {"op": "get"}, lock=asyncio.Lock())
    assert ws.sent[-1] == {"type": "reflexion", "op": "info", "enabled": False, "steps": 2}

    await voice_live._handle_reflexion(
        ws,
        "dialogue",
        {"op": "save", "enabled": True, "steps": 7},
        lock=asyncio.Lock(),
    )
    assert ws.sent[-1] == {
        "type": "reflexion",
        "op": "save",
        "ok": True,
        "enabled": True,
        "steps": 7,
    }
    assert agent.config.enable_self_refinement is True
    assert agent.config.max_refinement_iterations == 7
    stored = ProfileManager().load_profile("dialogue")
    assert stored.enable_self_refinement is True
    assert stored.max_refinement_iterations == 7
