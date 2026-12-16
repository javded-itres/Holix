"""Turn and tool hooks an agent extension can join.

The product hosts (TUI, Telegram, MAX, voice) stay outside this chain.
A framework agent calls these hooks on every turn and every tool.
"""

from __future__ import annotations

import inspect
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

CallNext = Callable[[], Awaitable[Any]]
TurnHook = Callable[..., Any]
ToolHook = Callable[..., Any]


@dataclass
class ToolCycleContext:
    """One tool call inside the agent loop."""

    name: str
    arguments: dict[str, Any]
    agent: Any = None
    result: Any = None
    metadata: dict[str, Any] = field(default_factory=dict)


class AgentCycle:
    """Hooks that run inside one agent, after its own extensions register."""

    def __init__(self) -> None:
        self._turns: list[TurnHook] = []
        self._tools: list[ToolHook] = []

    def clear(self) -> None:
        self._turns.clear()
        self._tools.clear()

    def on_turn(self, hook: TurnHook) -> None:
        """Call ``hook(phase, *, user_input, conversation_id, result)``.

        ``phase`` is ``"start"`` before the turn and ``"end"`` after it.
        """
        self._turns.append(hook)

    def on_tool(self, hook: ToolHook) -> None:
        """Call ``hook(ctx, call_next)`` around the tool. ``call_next`` runs the tool."""
        self._tools.append(hook)

    async def emit_turn(
        self,
        phase: str,
        *,
        user_input: str,
        conversation_id: str,
        result: str | None = None,
    ) -> None:
        for hook in self._turns:
            try:
                outcome = hook(
                    phase,
                    user_input=user_input,
                    conversation_id=conversation_id,
                    result=result,
                )
                if inspect.isawaitable(outcome):
                    await outcome
            except Exception:
                logger.exception("agent cycle turn hook failed")

    async def run_tool(self, ctx: ToolCycleContext, terminal: CallNext) -> Any:
        async def _build(index: int) -> CallNext:
            if index >= len(self._tools):
                return terminal
            hook = self._tools[index]

            async def _next() -> Any:
                nxt = await _build(index + 1)
                return await nxt()

            async def _layer() -> Any:
                outcome = hook(ctx, _next)
                if inspect.isawaitable(outcome):
                    return await outcome
                return outcome

            return _layer

        start = await _build(0)
        result = await start()
        ctx.result = result
        return result
