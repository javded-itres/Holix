"""Dialogue graph: one model reply, then Reflexion when that setting is on."""

from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph

from core.graph.modes._compile import compile_mode_graph
from core.graph.nodes.chat_node import chat_node
from core.graph.nodes.reflect_node import reflect_node
from core.graph.state import HolixGraphState


def route_after_chat_reflect(state: HolixGraphState) -> str:
    """Retry the reply when Reflexion asks for another pass. Otherwise stop."""
    if state.get("needs_refinement"):
        return "chat"
    return END


def build_chat_graph(
    agent=None,
    checkpointer: Any = None,
    stream: bool = False,
):
    """Spoken dialogue. No tools. Reflexion runs only when the profile enables it."""
    graph = StateGraph(HolixGraphState)
    graph.add_node("chat", chat_node)
    graph.add_node("reflect", reflect_node)
    graph.add_edge(START, "chat")
    graph.add_edge("chat", "reflect")
    graph.add_conditional_edges(
        "reflect",
        route_after_chat_reflect,
        {"chat": "chat", END: END},
    )
    return compile_mode_graph(
        graph,
        agent=agent,
        checkpointer=checkpointer,
        stream=stream,
        execution_mode="chat",
    )
