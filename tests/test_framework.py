"""The framework surface keeps the current tool and extension classes."""

from __future__ import annotations

from core.extensions.agent_base import AgentExtensionBase
from core.framework import (
    AgentHost,
    BaseTool,
    apply_framework_memory,
    note_extension_requirement,
    requirement_warning,
    sdk_api_warning,
)
from core.tools.base import BaseTool as CoreBaseTool
from core.voice.command_host import DialogueCommandHost


def test_holix_core_alias_is_the_same_module() -> None:
    import core.extensions.agent_base as core_base
    import core.framework as core_framework
    import core.tools.base as core_tools
    import holix.core.extensions.agent_base as public_base
    import holix.core.framework as public_framework
    import holix.core.tools.base as public_tools

    assert public_tools.BaseTool is core_tools.BaseTool
    assert public_base.AgentExtensionBase is core_base.AgentExtensionBase
    assert public_framework.build_agent is core_framework.build_agent


def test_framework_reexports_the_current_classes() -> None:
    assert BaseTool is CoreBaseTool
    assert AgentExtensionBase.__name__ == "AgentExtensionBase"


def test_current_release_satisfies_the_old_requirement() -> None:
    assert requirement_warning(">=0.1.21", version="1.1.24") is None
    assert requirement_warning(">=1.1.24", version="1.1.24") is None


def test_a_future_requirement_warns_and_does_not_raise() -> None:
    message = requirement_warning(">=9.0", version="1.1.24")
    assert message is not None
    assert "9.0" in message
    note_extension_requirement(type("Ext", (), {"name": "future", "requires_holix": ">=9.0"})())


def test_unreadable_requirement_is_ignored() -> None:
    assert requirement_warning("latest", version="1.1.24") is None
    assert requirement_warning("", version="1.1.24") is None


def test_framework_memory_is_a_separate_directory() -> None:
    from pathlib import Path

    from core.di.runtime_config import HolixRuntimeConfig

    config = HolixRuntimeConfig.from_settings()
    own = apply_framework_memory(config, enabled=True, namespace="framework")
    assert Path(own.vector_db_path).parts[-3:] == ("memory", "framework", "vector_db")
    assert Path(own.memory_db_path).parts[-2:] == ("framework", "memory.db")
    assert Path(own.ltm_db_path).parts[-2:] == ("framework", "ltm.db")
    assert own.vector_db_path != config.vector_db_path
    assert own.enable_long_term_memory is True


def test_framework_memory_path_and_skill_switch() -> None:
    from pathlib import Path

    from core.di.runtime_config import HolixRuntimeConfig
    from core.framework import prepare_framework_config

    config = HolixRuntimeConfig.from_settings()
    prepared = prepare_framework_config(
        config,
        memory_path="/tmp/holix-framework-memory",
        auto_skills=False,
    )
    root = Path("/tmp/holix-framework-memory").resolve()
    assert prepared.vector_db_path == str(root / "vector_db")
    assert prepared.memory_db_path == str(root / "memory.db")
    assert prepared.auto_create_skills is False


def test_disabled_skill_creation_does_not_propose() -> None:
    import asyncio
    from types import SimpleNamespace

    from core.skills.self_improve import maybe_propose_skill

    agent = SimpleNamespace(
        config=SimpleNamespace(auto_create_skills=False),
        skills=object(),
    )
    assert asyncio.run(maybe_propose_skill(agent, "c", [], "готово")) is None


def test_framework_memory_can_be_turned_off() -> None:
    from core.di.runtime_config import HolixRuntimeConfig

    config = HolixRuntimeConfig.from_settings()
    off = apply_framework_memory(config, enabled=False)
    assert off.enable_long_term_memory is False
    assert off.vector_backend == "memory"
    assert off.auto_summarize_conversations is False
    assert "/memory/framework/off/" in off.vector_db_path.replace("\\", "/")


def test_sdk_api_one_is_quiet() -> None:
    assert sdk_api_warning() is None


def test_framework_turns_product_hosts_off() -> None:
    from core.di.runtime_config import HolixRuntimeConfig
    from core.framework import is_product_host, prepare_framework_config, product_host_name

    config = HolixRuntimeConfig.from_settings()
    assert config.product_hosts is True
    assert not hasattr(config, "framework_extensions")
    prepared = prepare_framework_config(config)
    assert prepared.product_hosts is False
    assert product_host_name("telegram") is True
    assert product_host_name("voice") is True
    assert product_host_name("echo") is False
    assert is_product_host(type("Host", (), {"name": "booth", "product_host": True})()) is True


def test_framework_registry_omits_host_tools() -> None:
    from core.tools.registry import ToolRegistry

    registry = ToolRegistry(include_product_hosts=False)
    registry.register_all()
    names = set(registry.tools)
    assert "send_chat_files" not in names
    assert "device_action" not in names
    assert "request_admin_support" not in names
    assert "read_file" in names


def test_framework_extension_joins_the_cycle(monkeypatch) -> None:
    import asyncio
    from types import SimpleNamespace

    from core.extensions.agent_registry import register_agent_extensions
    from core.tools.base import BaseTool

    class Ping(BaseTool):
        def __init__(self) -> None:
            super().__init__()
            self.name = "cycle_ping"
            self.description = "ping"
            self.risk_level = "no"
            self.parameters = {"type": "object", "properties": {}}

        async def execute(self, **kwargs: object) -> str:
            del kwargs
            return "pong"

    seen: list[str] = []

    class Ext:
        name = "echo"
        permissions = frozenset({"tools"})

        def register_tools(self, registry, agent) -> None:
            del agent
            registry.register(Ping())

        def register_cycle(self, cycle, agent) -> None:
            del agent

            async def note(ctx, call_next):
                seen.append(ctx.name)
                return await call_next()

            cycle.on_tool(note)

    class HostExt:
        name = "telegram"
        permissions = frozenset({"tools"})

        def register_tools(self, registry, agent) -> None:
            del registry, agent
            raise AssertionError("telegram host must stay off")

    monkeypatch.setattr(
        "core.extensions.agent_registry.discover_agent_extensions",
        lambda profile: (HostExt(),),
    )
    monkeypatch.setattr(
        "core.extensions.agent_registry._apply_settings",
        lambda ext, profile: {},
    )
    monkeypatch.setattr(
        "core.extensions.control.is_extension_blocked",
        lambda profile, name: (False, ""),
    )

    agent = SimpleNamespace(
        config=SimpleNamespace(profile_name="default", product_hosts=False),
        extensions_to_register=(Ext(),),
        tools=__import__("core.tools.registry", fromlist=["ToolRegistry"]).ToolRegistry(),
        client=None,
    )
    names = register_agent_extensions(agent)
    assert "telegram" not in names
    assert "echo" in names
    assert "cycle_ping" in agent.tools.tools

    class Call:
        class function:
            name = "cycle_ping"
            arguments = "{}"

    result = asyncio.run(agent.tools.execute(Call(), "framework"))
    assert result == "pong"
    assert seen == ["cycle_ping"]


def test_voice_page_is_an_agent_host() -> None:
    class Session:
        execution_mode = "auto"
        conversation_id = "voice"

        def __init__(self) -> None:
            self.events: list[str] = []

        def set_execution_mode(self, mode: str) -> None:
            self.execution_mode = mode

        def _emit_now(self, event: object) -> None:
            self.events.append(str(event))

        def submit_text(self, message: str, mode: str) -> None:
            del message, mode

    host = DialogueCommandHost(Session())
    assert isinstance(host, AgentHost)
