"""Dialogue graph: one model reply, then stop."""

from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph

from core.graph.modes._compile import compile_mode_graph
from core.graph.nodes.chat_node import chat_node
from core.graph.state import HolixGraphState


def build_chat_graph(
    agent=None,
    checkpointer: Any = None,
    stream: bool = False,
):
    """Spoken dialogue. No memory search, tools, or reflection."""
    graph = StateGraph(HolixGraphState)
    graph.add_node("chat", chat_node)
    graph.add_edge(START, "chat")
    graph.add_edge("chat", END)
    return compile_mode_graph(
        graph,
        agent=agent,
        checkpointer=checkpointer,
        stream=stream,
        execution_mode="chat",
    )
