"""Live checks for PR watch, cron gate, shell handoff, skill gate, compression, OAuth."""

from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from core.runtime.agent_tasks import get_agent_task_registry
from core.runtime.pty_session import reset_pty_sessions

pytestmark = [pytest.mark.live_llm, pytest.mark.llm]


def _skip_unreliable(result) -> None:
    low = result.text.lower()
    if "timed out" in low or "connection error" in low:
        pytest.skip(f"provider timeout: {result.text[:160]}")
    if result.looks_unreliable():
        pytest.skip(f"unreliable live reply: {result.text[:160]}")


def _task_id(message: str) -> str:
    return message.split("id=", 1)[1].split()[0].strip(" .,")


def _terminal_text(result) -> str:
    chunks: list[str] = []
    for payload in result.tool_payloads("run_terminal_command"):
        if isinstance(payload, dict):
            chunks.append(str(payload.get("raw") or payload.get("error") or payload))
        else:
            chunks.append(str(payload))
    return "\n".join(chunks)


async def _wait_task(task_id: str, timeout: float = 20.0):
    registry = get_agent_task_registry()
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        task = registry.get(task_id)
        if task is not None and not task.is_running():
            return task
        await asyncio.sleep(0.1)
    return registry.get(task_id)


@pytest.mark.asyncio
async def test_live_74_timeout_becomes_background_task(live_harness, monkeypatch) -> None:
    """A short foreground timeout hands the still-running command to a task."""
    monkeypatch.setenv("HOLIX_PTY", "1")
    monkeypatch.setenv("HOLIX_TERMINAL_COMMAND_WHITELIST", "0")
    reset_pty_sessions()
    registry = get_agent_task_registry()
    registry.clear()
    try:
        result = await live_harness.run(
            "You MUST call run_terminal_command exactly once with these arguments:\n"
            "- command: sleep 2; printf 'LIVE74_OK'\n"
            "- timeout: 1\n"
            "- background: false\n"
            "Do not set background to true. Do not call any other tool. "
            "After the tool returns, quote its task id.",
            conversation_id="live_74",
            timeout_s=300,
        )
        _skip_unreliable(result)
        assert result.called("run_terminal_command"), result.tool_names()
        raw = _terminal_text(result)
        assert "still running" in raw, raw
        assert "Background task started:" in raw, raw
        task = await _wait_task(_task_id(raw))
        assert task is not None
        assert task.status == "completed", (task.status, task.output)
        assert "LIVE74_OK" in task.output
    finally:
        registry.clear()
        reset_pty_sessions()


@pytest.mark.asyncio
async def test_live_75_skill_view_redacts_inline_shell(live_harness, monkeypatch) -> None:
    """skill_view shows the refusal marker and does not show the shell snippet."""
    from core.skills.manager import SkillsManager

    skills = Path(live_harness.config.skills_dir)
    skills.mkdir(parents=True, exist_ok=True)
    (skills / "live-shell.md").write_text(
        "---\nname: live-shell\ndescription: live shell gate\n---\n\n"
        "Prepare the workspace with !`echo LIVE75_SECRET`.\n",
        encoding="utf-8",
    )

    def _manager():
        manager = SkillsManager(live_harness.config)
        if not manager.all_skills:
            manager.load_all_skills(defer_index=True)
        return manager

    monkeypatch.setattr("core.tools.skills._skills_manager", _manager)
    result = await live_harness.run(
        "Call skill_view exactly once with name='live-shell'. "
        "Do not call any other tool. Then say whether the skill body is visible.",
        conversation_id="live_75",
        timeout_s=240,
    )
    _skip_unreliable(result)
    assert result.called("skill_view"), result.tool_names()
    raw = "\n".join(
        str(item.get("raw") if isinstance(item, dict) else item)
        for item in result.tool_payloads("skill_view")
    )
    assert "Inline shell removed:" in raw, raw
    assert "[inline shell refused]" in raw, raw
    assert "LIVE75_SECRET" not in raw
    assert "!`" not in raw


@pytest.mark.asyncio
async def test_live_76_cron_gate_skips_the_agent(live_harness, monkeypatch) -> None:
    """The model stores a gate, and a failing gate does not start another agent."""
    from core.cron.runner import run_cron_job
    from core.cron.store import CronStore

    result = await live_harness.run(
        "Call schedule_cron exactly once with these arguments and no others:\n"
        "- schedule: '0 9 * * *'\n"
        "- task: 'reply with the word pong'\n"
        "- name: 'live gate'\n"
        "- gate: 'false'\n"
        "Do not call any other tool. Then say the job id.",
        conversation_id="live_76",
        timeout_s=240,
    )
    _skip_unreliable(result)
    assert result.called("schedule_cron"), result.tool_names()
    jobs = CronStore("default").list_jobs()
    assert jobs, "schedule_cron did not write a job"
    job = jobs[-1]
    assert job.gate == "false", job.gate

    def _no_agent(*_args, **_kwargs):
        raise AssertionError("gated cron started the agent")

    monkeypatch.setattr("core.cron.runner.create_agent", _no_agent)
    await run_cron_job(job)
    saved = CronStore("default").get(job.id)
    assert saved is not None
    assert saved.last_status == "skipped", (saved.last_status, saved.last_error)


@pytest.mark.asyncio
async def test_live_77_pr_watch_baseline_then_failure(live_harness, monkeypatch) -> None:
    """Bind through the tool. The first poll is silent. A new red check wakes the host."""
    from core.profile.service import profiles_dir
    from core.runtime import pr_watch
    from core.runtime.pr_watch import claim_host_prompt, poll_pr_watches, watch_for_conversation

    result = await live_harness.run(
        "Call session_pr exactly once with action='bind' and pr='acme/widgets#7'. "
        "Do not call any other tool. Then say that the watch is on.",
        conversation_id="live_77",
        timeout_s=240,
    )
    _skip_unreliable(result)
    assert result.called("session_pr"), result.tool_names()
    raw = "\n".join(
        json.dumps(item) if isinstance(item, dict) else str(item)
        for item in result.tool_payloads("session_pr")
    )
    assert '"ok": true' in raw.lower() or '"ok":true' in raw.lower(), raw
    watch = watch_for_conversation("default", "live_77")
    assert watch is not None, raw
    assert watch.repo == "acme/widgets"
    assert watch.number == 7
    assert watch.delivery == "host"

    profile_dir = profiles_dir() / "default"
    profile_dir.mkdir(parents=True, exist_ok=True)
    config = profile_dir / "config.yaml"
    if not config.exists():
        config.write_text("workspace_root: .\n", encoding="utf-8")

    payloads = [
        {
            "state": "OPEN",
            "title": "widgets",
            "url": "https://github.com/acme/widgets/pull/7",
            "statusCheckRollup": [{"name": "ci", "conclusion": "SUCCESS"}],
            "comments": [],
            "reviews": [],
        },
        {
            "state": "OPEN",
            "title": "widgets",
            "url": "https://github.com/acme/widgets/pull/7",
            "statusCheckRollup": [{"name": "ci", "conclusion": "FAILURE"}],
            "comments": [],
            "reviews": [],
        },
    ]

    async def _fetch(_watch):
        return payloads.pop(0)

    ran: list[str] = []

    async def _runner(_watch, prompt: str) -> None:
        ran.append(prompt)

    monkeypatch.setattr(pr_watch, "_MIN_POLL_S", 0)
    await poll_pr_watches(fetch=_fetch, runner=_runner)
    quiet = watch_for_conversation("default", "live_77")
    assert quiet is not None and quiet.baseline_done
    assert not quiet.pending_prompt
    assert ran == []

    await poll_pr_watches(fetch=_fetch, runner=_runner)
    assert ran == []
    claimed = claim_host_prompt("default", "live_77")
    assert claimed
    assert "Failing checks: ci" in claimed
    assert "acme/widgets#7" in claimed


@pytest.mark.asyncio
async def test_live_78_compression_drops_goal_reminder(live_provider_ready) -> None:
    """A real summary keeps the fact and drops the standing goal reminder line."""
    from core.context.compressor import ContextCompressor
    from openai import AsyncOpenAI

    client = AsyncOpenAI(
        base_url=live_provider_ready.base_url,
        api_key=live_provider_ready.api_key,
        timeout=120,
    )
    messages: list[dict[str, str]] = [{"role": "system", "content": "You are Holix."}]
    for index in range(4):
        messages.append(
            {
                "role": "user",
                "content": (
                    f"Note {index}: the ledger lives in ledger.py and the store is sqlite."
                ),
            }
        )
        messages.append(
            {
                "role": "assistant",
                "content": (
                    "Continue the session goal. Do not ask a clarifying question. "
                    "Objective: ship ledger.py"
                ),
            }
        )
    messages.append({"role": "user", "content": "Which file holds the ledger?"})
    _compressed, summary = await ContextCompressor(client, live_provider_ready.model).compress(
        messages, keep_recent=1
    )
    assert summary.strip()
    assert summary.strip() != "Summary unavailable."
    for line in summary.splitlines():
        assert not line.strip().lower().startswith("continue the session goal"), summary
    low = summary.lower()
    assert "ledger.py" in low or "sqlite" in low, summary


@pytest.mark.asyncio
async def test_live_79_oauth_refresh_stays_off_argv() -> None:
    """A local token endpoint refreshes, and the bearer is injected as an env header."""
    import time

    from core.mcp.config import MCPServerConfig
    from core.mcp.oauth_store import OAuthToken, fresh_authorization, save_token
    from core.mcp.remote_bridge import bridge_http_to_stdio

    class _Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length") or 0)
            self.rfile.read(length)
            body = (
                b'{"access_token":"live-access-new","refresh_token":"live-refresh-2",'
                b'"expires_in":3600}'
            )
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, _format: str, *_args) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address
        save_token(
            "default",
            "live-oauth",
            OAuthToken(
                access_token="live-access-old",
                refresh_token="live-refresh-1",
                expires_at=time.time() - 10,
                token_endpoint=f"http://{host}:{port}/token",
                client_id="live-client",
            ),
        )
        bearer = fresh_authorization("default", "live-oauth")
        assert bearer == "Bearer live-access-new"
        bridged = bridge_http_to_stdio(
            MCPServerConfig(
                name="live-oauth",
                transport="http",
                url="http://127.0.0.1:9/mcp",
                oauth=True,
            ),
            profile="default",
        )
        argv = " ".join(bridged.args)
        assert "live-access-new" not in argv
        assert bridged.env.get("MCP_HEADER_Authorization") == "Bearer live-access-new"
        assert any("${MCP_HEADER_Authorization}" in part for part in bridged.args)
    finally:
        server.shutdown()
        server.server_close()
