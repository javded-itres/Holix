"""save_custom_agent writes the Agents tab, not a Holix profile."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from core.prompt_builder import build_system_prompt, tools_prompt_policy
from core.tools.aliases import TOOL_ALIASES
from core.tools.lazy_schema import CORE_TOOL_NAMES
from core.tools.subagents import SaveCustomAgentTool, register_subagent_tools
from core.tools.tool_search import _score


@pytest.fixture
def holix_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOLIX_HOME", str(tmp_path))
    saved: dict = {}

    class _Manager:
        def load_profile(self, profile: str):
            return SimpleNamespace(
                profile_name=profile,
                mcp_assignments={},
                skill_assignments={},
                agent_models={},
            )

        def save_profile(self, profile: str, config: object) -> None:
            saved["profile"] = profile
            saved["config"] = config

    monkeypatch.setattr("core.profile.get_profile_manager", lambda: _Manager())
    return saved


def _tool(profile: str = "dialogue") -> SaveCustomAgentTool:
    parent = SimpleNamespace(config=SimpleNamespace(profile_name=profile))
    return SaveCustomAgentTool(parent)


def test_create_agent_is_on_the_core_tool_list() -> None:
    assert "save_custom_agent" in CORE_TOOL_NAMES
    assert TOOL_ALIASES["create_agent"] == "save_custom_agent"
    policy = tools_prompt_policy()
    assert "save_custom_agent" in policy
    assert "holix profile create" in policy
    prompt = build_system_prompt("", [], profile_name="no-such-profile")
    assert "save_custom_agent" in prompt
    assert "holix profile create" in prompt


def test_tool_search_finds_save_before_a_profile_command() -> None:
    tool = _tool()
    query = "agent profile create new agent spawn agent"
    score = _score(query, tool.name, tool.description)
    assert score >= 4
    assert "Agents tab" in tool.description
    assert "holix profile create" in tool.description


@pytest.mark.asyncio
async def test_save_custom_agent_upserts_the_profile_registry(holix_home) -> None:
    from core.subagents.store import SubAgentTypeStore

    result = await _tool().execute(
        name="Blender",
        description="3D-художник Blender",
        system_prompt="Пиши скрипты в рабочей директории, не в /tmp.",
        tools=["read_file", "write_file", "terminal"],
        skills_inherit=True,
        mcp_inherit=True,
    )
    assert "Saved custom sub-agent 'blender'" in result
    assert "Holix profile was not created" in result
    saved = SubAgentTypeStore("dialogue").get("blender")
    assert saved is not None
    assert saved.tools == ["read_file", "write_file", "terminal"]
    assert "рабочей директории" in saved.system_prompt
    assert "profile" not in holix_home


@pytest.mark.asyncio
async def test_explicit_skills_sync_profile_bindings(holix_home) -> None:
    result = await _tool().execute(
        name="reporter",
        description="Отчёты",
        system_prompt="Пиши отчёты.",
        skills=["market-analysis-report"],
        skills_inherit=False,
    )
    assert "Saved custom sub-agent 'reporter'" in result
    assert holix_home["profile"] == "dialogue"
    assert holix_home["config"].skill_assignments["reporter"] == ["market-analysis-report"]


@pytest.mark.asyncio
async def test_save_custom_agent_rejects_a_profile_or_builtin_name(holix_home) -> None:
    from core.subagents.store import SubAgentTypeStore

    reserved = await _tool().execute(name="main", description="x", system_prompt="role")
    builtin = await _tool().execute(name="coder", description="x", system_prompt="role")
    assert reserved.startswith("Error:")
    assert builtin.startswith("Error:")
    assert SubAgentTypeStore("dialogue").get("main") is None
    assert SubAgentTypeStore("dialogue").get("coder") is None


def test_register_subagent_tools_includes_save() -> None:
    class _Registry:
        def __init__(self) -> None:
            self.tools: dict = {}

        def register(self, tool) -> None:
            self.tools[tool.name] = tool

    registry = _Registry()
    register_subagent_tools(
        registry, SimpleNamespace(config=SimpleNamespace(profile_name="dialogue"))
    )
    assert "save_custom_agent" in registry.tools
