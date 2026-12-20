"""Agents tab: shared registry over the voice socket, brief progress, run scope."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import api.routers.voice_live as voice_live
import pytest
from core.agent_events import AgentEventBus, AssistantDeltaEvent
from core.subagents.store import CustomSubAgentType, SubAgentTypeStore
from core.tools.execution_context import (
    agent_persona_scope,
    get_agent_persona,
    get_mcp_assignments_override,
    get_skill_allowlist_override,
    mcp_assignments_scope,
    reset_agent_persona_scope,
    reset_mcp_assignments_scope,
)
from core.voice.hooks import AgentVoiceHooks


class _Ws:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.closed = False

    async def send_json(self, payload: dict) -> None:
        self.sent.append(payload)

    async def close(self, code: int = 1000) -> None:
        self.closed = True


def _session() -> SimpleNamespace:
    agent = SimpleNamespace(
        client=None,
        model="dialogue",
        config=SimpleNamespace(
            mcp_servers={
                "playwright": {"transport": "stdio", "command": "npx"},
                "broken": {},
            }
        ),
        events=AgentEventBus(),
        get_skills=lambda: {"codebase-recon": {"description": "Рекон APK"}},
    )
    return SimpleNamespace(hooks=SimpleNamespace(_agent=agent), conversation_id="voice-a")


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOLIX_HOME", str(tmp_path))
    monkeypatch.setenv("HOLIX_LAZY_TOOLS", "0")
    return tmp_path


def _fake_profile_manager(monkeypatch) -> dict:
    saved: dict = {}

    class _Manager:
        def load_profile(self, profile: str):
            return SimpleNamespace(mcp_assignments={}, skill_assignments={}, agent_models={})

        def save_profile(self, profile: str, config: object) -> None:
            saved["profile"] = profile
            saved["config"] = config

    monkeypatch.setattr("core.profile.get_profile_manager", lambda: _Manager())
    return saved


@pytest.mark.asyncio
async def test_agents_list_shows_custom_and_builtin(home) -> None:
    SubAgentTypeStore("dialogue").upsert(
        CustomSubAgentType(name="coder-x", description="Go helper", system_prompt="role")
    )
    ws, lock = _Ws(), asyncio.Lock()

    await voice_live._handle_agents(ws, _session(), "dialogue", {"op": "list"}, lock=lock)

    msg = ws.sent[-1]
    assert msg["type"] == "agents" and msg["op"] == "list"
    row = next(item for item in msg["items"] if item["name"] == "coder-x")
    assert row["builtin"] is False
    assert row["description"] == "Go helper"
    assert any(item["builtin"] is True for item in msg["items"])


@pytest.mark.asyncio
async def test_agents_catalog_lists_installed_mcp_and_skills(home) -> None:
    ws, lock = _Ws(), asyncio.Lock()

    await voice_live._handle_agents(ws, _session(), "dialogue", {"op": "catalog"}, lock=lock)

    msg = ws.sent[-1]
    assert [server["name"] for server in msg["servers"]] == ["playwright"]
    assert msg["skills"] == [{"name": "codebase-recon", "description": "Рекон APK", "category": ""}]


@pytest.mark.asyncio
async def test_agents_save_persists_type_and_profile_bindings(home, monkeypatch) -> None:
    saved = _fake_profile_manager(monkeypatch)
    ws, lock = _Ws(), asyncio.Lock()

    await voice_live._handle_agents(
        ws,
        _session(),
        "dialogue",
        {
            "op": "save",
            "item": {
                "name": "go-helper",
                "description": "Помогаю с Go",
                "system_prompt": "Ты Go-инженер.",
                "skills": ["codebase-recon"],
                "skills_inherit": False,
                "mcp_servers": ["playwright"],
                "mcp_inherit": False,
            },
        },
        lock=lock,
    )

    assert ws.sent[-1]["op"] == "saved" and ws.sent[-1]["ok"] is True
    custom = SubAgentTypeStore("dialogue").get("go-helper")
    assert custom is not None and custom.system_prompt == "Ты Go-инженер."
    config = saved["config"]
    assert config.mcp_assignments == {"go-helper": ["playwright"]}
    assert config.skill_assignments == {"go-helper": ["codebase-recon"]}


@pytest.mark.asyncio
async def test_agents_save_rejects_a_reserved_name(home, monkeypatch) -> None:
    _fake_profile_manager(monkeypatch)
    ws, lock = _Ws(), asyncio.Lock()

    await voice_live._handle_agents(
        ws,
        _session(),
        "dialogue",
        {"op": "save", "item": {"name": "main", "system_prompt": "role"}},
        lock=lock,
    )

    assert ws.sent[-1]["op"] == "saved"
    assert ws.sent[-1]["ok"] is False
    assert "main" in ws.sent[-1]["text"].lower()


@pytest.mark.asyncio
async def test_agents_delete_removes_type(home, monkeypatch) -> None:
    _fake_profile_manager(monkeypatch)
    SubAgentTypeStore("dialogue").upsert(CustomSubAgentType(name="gone", system_prompt="x"))
    ws, lock = _Ws(), asyncio.Lock()

    await voice_live._handle_agents(
        ws, _session(), "dialogue", {"op": "delete", "name": "gone"}, lock=lock
    )

    assert ws.sent[-1]["op"] == "deleted" and ws.sent[-1]["ok"] is True
    assert SubAgentTypeStore("dialogue").get("gone") is None


class _Stream:
    def __init__(self, pieces: list[str]) -> None:
        self._pieces = list(pieces)

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self._pieces:
            raise StopAsyncIteration
        piece = self._pieces.pop(0)
        return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=piece))])


@pytest.mark.asyncio
async def test_agents_brief_streams_progress_and_returns_the_type(home) -> None:
    pieces = ["Ты ", "Go ", "инженер. ", "Пиши ", "тесты."]
    session = _session()
    session.hooks._agent.client = SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(create=lambda **_kwargs: _await(_Stream(pieces)))
        )
    )
    ws, lock = _Ws(), asyncio.Lock()

    await voice_live._handle_agents(
        ws,
        session,
        "dialogue",
        {"op": "brief", "id": "b1", "brief": "Помогаю с Go и тестами", "name": "go-helper"},
        lock=lock,
    )
    await _drain_briefs()

    states = [msg["state"] for msg in ws.sent if msg.get("op") == "brief"]
    assert states[0] == "start" and states[-1] == "done"
    assert "delta" in states
    done = ws.sent[-1]
    assert done["item"]["builtin"] is False
    assert done["item"]["name"].startswith("go-helper")


async def _await(value):
    return value


async def _drain_briefs() -> None:
    for _ in range(200):
        if not voice_live._brief_tasks:
            return
        await asyncio.sleep(0.01)


@pytest.mark.asyncio
async def test_agents_brief_rejects_a_too_short_description(home) -> None:
    ws, lock = _Ws(), asyncio.Lock()

    await voice_live._handle_agents(
        ws, _session(), "dialogue", {"op": "brief", "id": "b2", "brief": "x"}, lock=lock
    )
    await _drain_briefs()

    assert ws.sent[-1]["state"] == "error"


@pytest.mark.asyncio
async def test_voice_run_applies_the_custom_agent_scope(home, monkeypatch) -> None:
    SubAgentTypeStore("dialogue").upsert(
        CustomSubAgentType(
            name="go-helper",
            system_prompt="Ты Go-инженер.",
            skills=["codebase-recon"],
            skills_inherit=False,
            mcp_servers=["playwright"],
            mcp_inherit=False,
        )
    )
    seen: dict[str, object] = {}

    async def fake_run(*_args, **_kwargs):
        seen["persona"] = get_agent_persona()
        seen["mcp"] = get_mcp_assignments_override()
        seen["skills"] = get_skill_allowlist_override()
        yield AssistantDeltaEvent(content="Готов.")

    monkeypatch.setattr("core.runtime.executor.run_holix", fake_run)
    hooks = AgentVoiceHooks(object(), profile="dialogue")

    pieces = [
        piece
        async for piece in hooks.reply("привет", "voice-a", asyncio.Event(), run_agent="go-helper")
    ]

    assert "Готов." in pieces
    assert seen["persona"] == "Ты Go-инженер."
    assert seen["mcp"] == {"main": ["playwright"]}
    assert seen["skills"] == {"codebase-recon"}
    # Scopes are per task and must not leak into the next turn.
    assert get_agent_persona() == ""
    assert get_mcp_assignments_override() is None
    assert get_skill_allowlist_override() is None


def test_mcp_override_narrows_offered_schemas(monkeypatch) -> None:
    monkeypatch.setenv("HOLIX_LAZY_TOOLS", "0")
    from core.tools.registry import ToolRegistry

    class _Tool:
        def __init__(self, name: str) -> None:
            self.name = name

        def to_openai_schema(self) -> dict:
            return {"type": "function", "function": {"name": self.name}}

    registry = ToolRegistry(profile_name="dialogue")
    registry.tools = {
        name: _Tool(name) for name in ("read_file", "mcp_playwright_click", "mcp_github_issue_open")
    }
    registry._mcp_assignments = {}
    registry._session_enabled_tools = set()

    token = mcp_assignments_scope({"main": ["playwright"]})
    try:
        names = {schema["function"]["name"] for schema in registry.get_end_tool_schemas()}
    finally:
        reset_mcp_assignments_scope(token)

    assert "read_file" in names
    assert "mcp_playwright_click" in names
    assert "mcp_github_issue_open" not in names


def test_chat_prompt_carries_the_agent_role(monkeypatch) -> None:
    from core.graph.nodes.chat_node import dialogue_system_prompt

    agent = SimpleNamespace(config=SimpleNamespace(profile_name="dialogue"))
    token = agent_persona_scope("Ты Go-инженер.")
    try:
        prompt = dialogue_system_prompt(agent)
    finally:
        reset_agent_persona_scope(token)

    assert "## Роль агента" in prompt
    assert "Ты Go-инженер." in prompt


class _AgentHooks:
    """Fake voice hooks that record the agent bound to the turn."""

    def __init__(self) -> None:
        self.seen: list[str] = []

    async def transcribe(self, pcm: bytes, sample_rate: int) -> str:
        return ""

    async def reply(self, text, conversation_id, cancel, *, run_agent=""):
        del text, conversation_id, cancel
        self.seen.append(run_agent)
        yield "готово"

    async def synthesize(self, text, sample_rate, cancel):
        del text, sample_rate, cancel
        return
        yield b""


@pytest.mark.asyncio
async def test_submit_text_passes_the_agent_to_the_hooks() -> None:
    from core.voice.live import LiveVoiceSession

    hooks = _AgentHooks()
    session = LiveVoiceSession(hooks, conversation_id="voice-a")
    session.set_text_only(True)
    try:
        session.submit_text("привет", run_agent="go-helper")
        for _ in range(200):
            if session._turn is None or session._turn.done():
                break
            await asyncio.sleep(0.01)
        assert hooks.seen == ["go-helper"]
    finally:
        session.close()


@pytest.mark.asyncio
async def test_agents_save_edits_a_builtin_via_overlay(home, monkeypatch) -> None:
    from core.subagents.store import SubAgentOverlayStore

    saved = _fake_profile_manager(monkeypatch)
    ws, lock = _Ws(), asyncio.Lock()
    session = _session()

    await voice_live._handle_agents(
        ws,
        session,
        "dialogue",
        {
            "op": "save",
            "item": {
                "name": "coder",
                "description": "Мой кодер",
                "system_prompt": "Ты строгий Go-ревьюер.",
                "skills": ["codebase-recon"],
                "skills_inherit": False,
                "mcp_servers": ["playwright"],
                "mcp_inherit": False,
            },
        },
        lock=lock,
    )

    msg = ws.sent[-1]
    assert msg["op"] == "saved" and msg["ok"] is True
    assert msg["item"]["builtin"] is True and msg["item"]["overridden"] is True
    overlay = SubAgentOverlayStore("dialogue").get("coder")
    assert overlay is not None and overlay.system_prompt == "Ты строгий Go-ревьюер."
    assert saved["config"].mcp_assignments == {"coder": ["playwright"]}
    assert saved["config"].skill_assignments == {"coder": ["codebase-recon"]}

    await voice_live._handle_agents(ws, session, "dialogue", {"op": "list"}, lock=lock)
    row = next(item for item in ws.sent[-1]["items"] if item["name"] == "coder")
    assert row["system_prompt"] == "Ты строгий Go-ревьюер."

    await voice_live._handle_agents(
        ws, session, "dialogue", {"op": "delete", "name": "coder"}, lock=lock
    )
    assert ws.sent[-1]["ok"] is True
    assert SubAgentOverlayStore("dialogue").get("coder") is None

    await voice_live._handle_agents(ws, session, "dialogue", {"op": "list"}, lock=lock)
    row = next(item for item in ws.sent[-1]["items"] if item["name"] == "coder")
    assert row["overridden"] is False


@pytest.mark.asyncio
async def test_builtin_overlay_prompt_applies_to_the_run(home, monkeypatch) -> None:
    from core.subagents.store import SubAgentOverlayStore

    SubAgentOverlayStore("dialogue").merge("coder", system_prompt="Ты строгий Go-ревьюер.")
    seen: dict[str, object] = {}

    async def fake_run(*_args, **_kwargs):
        seen["persona"] = get_agent_persona()
        yield AssistantDeltaEvent(content="ok")

    monkeypatch.setattr("core.runtime.executor.run_holix", fake_run)
    agent = SimpleNamespace(config=SimpleNamespace(mcp_assignments={}, skill_assignments={}))
    hooks = AgentVoiceHooks(agent, profile="dialogue")

    async for _piece in hooks.reply("привет", "voice-a", asyncio.Event(), run_agent="coder"):
        pass

    assert seen["persona"] == "Ты строгий Go-ревьюер."


@pytest.mark.asyncio
async def test_voice_turn_uses_the_session_agent_binding() -> None:
    """Voice turns carry no say payload: the session default must apply."""
    from core.voice.live import LiveVoiceSession

    hooks = _AgentHooks()
    session = LiveVoiceSession(hooks, conversation_id="voice-a")
    session.set_text_only(True)
    try:
        assert session.set_run_agent(" Go-Helper ") == "go-helper"
        session.submit_text("привет")
        for _ in range(200):
            if session._turn is None or session._turn.done():
                break
            await asyncio.sleep(0.01)
        assert hooks.seen == ["go-helper"]

        # An explicit per-message agent still wins over the session default.
        session.submit_text("ещё", run_agent="coder")
        for _ in range(200):
            if session._turn is None or session._turn.done():
                break
            await asyncio.sleep(0.01)
        assert hooks.seen[-1] == "coder"

        # Clearing the binding returns the dialogue to the main agent.
        session.set_run_agent("")
        session.submit_text("снова")
        for _ in range(200):
            if session._turn is None or session._turn.done():
                break
            await asyncio.sleep(0.01)
        assert hooks.seen[-1] == ""
    finally:
        session.close()
