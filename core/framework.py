"""Stable entry for a Holix agent built beside the product.

Import this module from a package. The classes are the same objects the
gateway and the CLI already use, so an existing tool keeps working.
"""

from __future__ import annotations

import logging
from typing import Any, Protocol, runtime_checkable

from core.extensions.agent_base import AgentExtensionBase, SlashCommandSpec
from core.extensions.cycle import AgentCycle
from core.tools.base import BaseTool

logger = logging.getLogger(__name__)

__all__ = [
    "AgentCycle",
    "AgentExtensionBase",
    "AgentHost",
    "BaseTool",
    "SlashCommandSpec",
    "build_agent",
    "holix_version",
    "note_extension_requirement",
    "is_product_host",
    "product_host_name",
    "requirement_warning",
    "sdk_api_warning",
]

# Surfaces a framework agent does not start. A custom extension keeps its own name.
PRODUCT_HOSTS = frozenset({"tui", "telegram", "max", "audio", "voice"})


def product_host_name(name: str) -> bool:
    """True for the built-in TUI, Telegram, MAX, and voice hosts."""
    return str(name or "").strip().lower() in PRODUCT_HOSTS


def is_product_host(ext: object) -> bool:
    """A host declares itself with ``product_host = True``, or uses a known name."""
    if bool(getattr(ext, "product_host", False)):
        return True
    return product_host_name(str(getattr(ext, "name", "") or ""))


_OPS = (">=", "<=", "==", "!=", ">", "<")


def holix_version() -> str:
    """Installed Holix version. ``0.0.0`` when metadata is missing."""
    try:
        from importlib.metadata import version

        return version("Holix")
    except Exception:
        return "0.0.0"


def _numbers(text: str) -> tuple[int, ...] | None:
    parts: list[int] = []
    for piece in text.split("."):
        digits = ""
        for char in piece:
            if not char.isdigit():
                break
            digits += char
        if not digits:
            return None
        parts.append(int(digits))
    return tuple(parts)


def _compare(left: tuple[int, ...], right: tuple[int, ...]) -> int:
    width = max(len(left), len(right))
    a = left + (0,) * (width - len(left))
    b = right + (0,) * (width - len(right))
    if a > b:
        return 1
    if a < b:
        return -1
    return 0


def _matches(op: str, current: tuple[int, ...], wanted: tuple[int, ...]) -> bool:
    order = _compare(current, wanted)
    if op == ">=":
        return order >= 0
    if op == "<=":
        return order <= 0
    if op == ">":
        return order > 0
    if op == "<":
        return order < 0
    if op == "==":
        return order == 0
    if op == "!=":
        return order != 0
    return True


def requirement_warning(requires_holix: str, *, version: str | None = None) -> str | None:
    """Return a warning when ``requires_holix`` does not match.

    An empty or unreadable specifier returns ``None``. Callers keep loading
    the extension either way.
    """
    spec = (requires_holix or "").strip()
    if not spec or spec in {"—", "*"}:
        return None
    current_text = version or holix_version()
    current = _numbers(current_text)
    if current is None:
        return None
    for clause in spec.split(","):
        clause = clause.strip()
        if not clause:
            continue
        op = next((item for item in _OPS if clause.startswith(item)), "")
        if not op:
            return None
        wanted = _numbers(clause[len(op) :].strip())
        if wanted is None:
            return None
        if not _matches(op, current, wanted):
            return f"расширение просит Holix {spec}, сейчас {current_text}"
    return None


def sdk_api_warning() -> str | None:
    """Warn when the installed SDK speaks a different API generation."""
    try:
        from holix_sdk import __api_version__
    except Exception:
        return None
    try:
        api = int(__api_version__)
    except (TypeError, ValueError):
        return None
    if api == 1:
        return None
    return f"holix_sdk API {api}, Holix ждёт API 1"


_api_noted = False


def note_extension_requirement(ext: object) -> None:
    """Log a mismatch and continue. Never skip or raise."""
    global _api_noted
    requires = str(getattr(ext, "requires_holix", "") or "")
    message = requirement_warning(requires)
    if message:
        name = str(getattr(ext, "name", "") or type(ext).__name__)
        logger.warning("%s: %s", name, message)
    if not _api_noted:
        _api_noted = True
        api = sdk_api_warning()
        if api:
            logger.warning(api)


@runtime_checkable
class AgentHost(Protocol):
    """What a dialogue needs for ``/help`` and ``/clear``.

    Telegram, the TUI, and the voice page already have these methods.
    Other slash commands stay optional and are checked by the command router.
    """

    streaming_enabled: bool

    def transcript_write(self, content: Any) -> None:
        """Show one line in the dialogue."""

    def action_help(self) -> None:
        """List the slash commands this host can run."""

    def action_clear_chat(self) -> None:
        """Drop the visible dialogue."""

    def _refresh_status_bar(self) -> None:
        """Refresh the mode line after a command changes it."""


def _memory_namespace(name: str) -> str:
    cleaned = "".join(ch for ch in (name or "").strip() if ch.isalnum() or ch in "-_")
    return cleaned or "framework"


def apply_framework_memory(
    config: Any,
    *,
    enabled: bool = True,
    namespace: str = "framework",
    memory_path: str | None = None,
) -> Any:
    """Point a framework agent at its own files, or turn memory off.

    The CLI and the gateway keep the profile database. Only ``build_agent``
    uses this. ``memory_path`` is the directory for this agent's files.
    Skills markdown stays in the profile; the vector index does not.
    """
    from dataclasses import replace
    from pathlib import Path

    space = _memory_namespace(namespace)
    chosen = str(memory_path or "").strip()
    if chosen:
        root = Path(chosen).expanduser().resolve()
    else:
        data = str(getattr(config, "data_dir", "") or "").strip()
        if data:
            root = Path(data) / "memory" / space
        else:
            root = Path(getattr(config, "vector_db_path", "data/memory/vector_db")).parent / space
    if not enabled:
        off = root / "off"
        return replace(
            config,
            enable_long_term_memory=False,
            auto_summarize_conversations=False,
            vector_backend="memory",
            memory_db_path=str(off / "memory.db"),
            ltm_db_path=str(off / "ltm.db"),
            vector_db_path=str(off / "vector_db"),
        )
    updates: dict[str, Any] = {
        "enable_long_term_memory": True,
        "memory_db_path": str(root / "memory.db"),
        "ltm_db_path": str(root / "ltm.db"),
        "vector_db_path": str(root / "vector_db"),
    }
    backend = str(getattr(config, "vector_backend", "chroma") or "chroma")
    if backend == "pgvector":
        table = str(getattr(config, "vector_table", "") or "holix_vectors")
        suffix = "_" + space.replace("-", "_")
        if not table.endswith(suffix):
            updates["vector_table"] = table + suffix
    return replace(config, **updates)


def prepare_framework_config(
    config: Any,
    *,
    execution_mode: str | None = None,
    memory: bool = True,
    memory_namespace: str = "framework",
    memory_path: str | None = None,
    auto_skills: bool = True,
) -> Any:
    """Apply framework memory and the skill-creation switch to a runtime config."""
    from dataclasses import replace

    config = apply_framework_memory(
        config,
        enabled=memory,
        namespace=memory_namespace,
        memory_path=memory_path,
    )
    config = replace(
        config,
        auto_create_skills=bool(auto_skills),
        product_hosts=False,
    )
    if execution_mode:
        return replace(config, execution_mode=execution_mode)
    return config


async def build_agent(
    profile: str | None = None,
    *,
    execution_mode: str | None = None,
    memory: bool = True,
    memory_namespace: str = "framework",
    memory_path: str | None = None,
    auto_skills: bool = True,
    extensions: Any = None,
    **kwargs: Any,
):
    """Build the same agent the CLI builds for a profile.

    ``execution_mode`` overrides the profile for this process only.
    ``memory=True`` stores vectors and dialogue under ``memory_path`` when it
    is set, otherwise in ``data/memory/<namespace>/`` of the profile.
    ``memory=False`` keeps vectors in the process and does not open Chroma.
    ``auto_skills=False`` skips proposing a new skill after the turn.
    This agent does not start the TUI, Telegram, MAX, or voice. ``extensions``
    are still registered into the turn (tools, middleware, and cycle hooks).
    The caller closes the agent when the session ends.
    """
    from core.di.container import create_agent, resolve_runtime_config

    if profile:
        from core.env_loader import bootstrap_profile_env
        from core.profile import init_profile

        bootstrap_profile_env(profile)
        config = resolve_runtime_config(init_profile(profile, prompt_key=False))
    else:
        config = resolve_runtime_config(None)
    config = prepare_framework_config(
        config,
        execution_mode=execution_mode,
        memory=memory,
        memory_namespace=memory_namespace,
        memory_path=memory_path,
        auto_skills=auto_skills,
    )
    state = "выключена" if not memory else "своя"
    logger.info(
        "Память фреймворка %s, каталог %s",
        state,
        config.vector_db_path,
    )
    return await create_agent(config, extensions=extensions, **kwargs)
