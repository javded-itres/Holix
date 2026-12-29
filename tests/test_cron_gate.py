"""Cron gate: a quiet command skips the agent."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from core.cron.gate import evaluate_gate
from core.cron.runner import run_cron_job
from core.cron.store import CronStore
from core.profile.service import ProfileManager


def _profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    profile = "cron_gate"

    def fake_dir(self, name: str) -> Path:
        path = tmp_path / name
        path.mkdir(parents=True, exist_ok=True)
        return path

    monkeypatch.setattr(ProfileManager, "get_profile_dir", fake_dir)
    return profile


@pytest.mark.asyncio
async def test_gate_skip_on_empty_stdout() -> None:
    decision = await evaluate_gate("true", cwd=None)
    assert decision.skip
    assert decision.reason == "gate found nothing"


@pytest.mark.asyncio
async def test_gate_keeps_stdout() -> None:
    decision = await evaluate_gate("printf 'ready'", cwd=None)
    assert not decision.skip
    assert decision.output == "ready"


@pytest.mark.asyncio
async def test_gate_skip_on_failure() -> None:
    decision = await evaluate_gate("false", cwd=None)
    assert decision.skip
    assert "gate failed" in decision.reason


@pytest.mark.asyncio
async def test_gate_blocks_dangerous_when_guard_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HOLIX_TERMINAL_DANGEROUS_PATTERNS", "true")
    monkeypatch.setenv("TERMINAL_DANGEROUS_PATTERNS", "true")
    decision = await evaluate_gate("echo reboot", cwd=None)
    assert decision.skip
    assert "gate blocked" in decision.reason


@pytest.mark.asyncio
async def test_gate_runs_when_guard_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HOLIX_TERMINAL_DANGEROUS_PATTERNS", "false")
    monkeypatch.setenv("TERMINAL_DANGEROUS_PATTERNS", "false")
    decision = await evaluate_gate("echo reboot", cwd=None)
    assert not decision.skip
    assert decision.output == "reboot"


@pytest.mark.asyncio
async def test_skipped_gate_does_not_start_the_agent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = _profile(tmp_path, monkeypatch)
    store = CronStore(profile)
    job = store.add(task="summarize", cron_expression="0 * * * *", gate="true")

    async def _agent(*_a, **_k):
        raise AssertionError("agent should not start")

    monkeypatch.setattr("core.cron.runner.create_agent", _agent)
    monkeypatch.setattr(
        "core.cron.runner.ProfileManager",
        lambda: SimpleNamespace(
            load_profile=lambda _p: SimpleNamespace(workspace_root=str(tmp_path))
        ),
    )
    await run_cron_job(job)
    saved = store.get(job.id)
    assert saved is not None
    assert saved.last_status == "skipped"
    assert saved.run_count == 1
    assert saved.last_run_at


@pytest.mark.asyncio
async def test_gate_stdout_is_prepended(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    profile = _profile(tmp_path, monkeypatch)
    store = CronStore(profile)
    job = store.add(task="summarize", cron_expression="0 * * * *", gate="printf 'two commits'")
    seen: list[str] = []

    class _Agent:
        pass

    async def _create(_runtime):
        return _Agent(), None

    async def _run(_agent, _job, *, prompt: str):
        seen.append(prompt)
        return "done"

    async def _persist(*_a, **_k):
        return ""

    monkeypatch.setattr("core.cron.runner.create_agent", _create)
    monkeypatch.setattr("core.cron.runner.resolve_runtime_config", lambda config: config)
    monkeypatch.setattr("core.cron.runner._run_agent_task", _run)
    monkeypatch.setattr("core.cron.runner.persist_cron_result", _persist)
    monkeypatch.setattr(
        "core.cron.runner.ProfileManager",
        lambda: SimpleNamespace(
            load_profile=lambda _p: SimpleNamespace(workspace_root=str(tmp_path))
        ),
    )
    await run_cron_job(job)
    assert seen
    assert "two commits" in seen[0]
    assert "summarize" in seen[0]
    assert store.get(job.id).last_status == "success"
