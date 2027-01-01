"""Live dialogue can stay a chat reply, or use Telegram's full tool loop."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from core.agent_events import AssistantDeltaEvent
from core.graph.builder import _MODE_BUILDERS, build_holix_graph
from core.graph.nodes.chat_node import chat_node
from core.voice.intent import (
    command_voice_mode,
    explicit_voice_mode,
    heuristic_voice_mode,
    parse_voice_mode,
)


def test_chat_mode_graph_is_not_react() -> None:
    assert _MODE_BUILDERS["chat"].__name__ == "build_chat_graph"
    compiled = build_holix_graph(execution_mode="chat")
    assert compiled._execution_mode == "chat"
    assert "react" not in compiled.get_graph().nodes
    assert "reflect" in compiled.get_graph().nodes


class _Stream:
    def __init__(self, chunks: list[object]) -> None:
        self._chunks = list(chunks)

    def __aiter__(self) -> _Stream:
        return self

    async def __anext__(self) -> object:
        if not self._chunks:
            raise StopAsyncIteration
        return self._chunks.pop(0)


@pytest.mark.asyncio
async def test_chat_node_replies_once_without_tools() -> None:
    seen: dict[str, object] = {}

    class _Completions:
        async def create(self, **kwargs: object) -> _Stream:
            seen["kwargs"] = kwargs
            delta = SimpleNamespace(content="Да, слышу.", reasoning_content=None)
            choice = SimpleNamespace(delta=delta, finish_reason="stop")
            return _Stream([SimpleNamespace(choices=[choice], usage=None)])

    class _Memory:
        def __init__(self) -> None:
            self.saved: list[tuple[str, str, str]] = []

        async def save_message(self, conversation_id: str, role: str, content: str) -> None:
            self.saved.append((conversation_id, role, content))

    memory = _Memory()
    events: list[object] = []
    agent = SimpleNamespace(
        client=SimpleNamespace(chat=SimpleNamespace(completions=_Completions())),
        model="dialogue",
        config=SimpleNamespace(temperature=0.2, profile_name="default"),
        model_manager=None,
        agent_slot="main",
        memory=memory,
        tools=None,
        skills=None,
        context_manager=None,
        events=None,
        emit=events.append,
    )
    result = await chat_node(
        {
            "conversation_id": "voice-default",
            "messages": [{"role": "user", "content": "ты здесь?"}],
            "execution_mode": "chat",
        },
        {"configurable": {"_agent": agent}},
    )
    assert "tools" not in seen["kwargs"]
    assert result["is_final"] is True
    assert result["final_response"] == "Да, слышу."
    assert result["tool_calls"] == []
    assert memory.saved == [("voice-default", "assistant", "Да, слышу.")]
    assert any(
        isinstance(event, AssistantDeltaEvent) and event.content == "Да, слышу." for event in events
    )


@pytest.mark.asyncio
async def test_voice_reply_uses_chat_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.voice.hooks import AgentVoiceHooks
    from core.voice.live import VoiceCue

    seen: dict[str, object] = {}

    async def fake_run(*args: object, **kwargs: object):
        del args
        seen["mode"] = kwargs.get("execution_mode")
        yield AssistantDeltaEvent(content="Да.")

    monkeypatch.setattr("core.runtime.executor.run_holix", fake_run)
    hooks = AgentVoiceHooks(object(), profile="default")
    pieces = [piece async for piece in hooks.reply("привет", "voice", asyncio.Event())]
    assert seen["mode"] == "chat"
    assert pieces[0] == VoiceCue(kind="mode", value="chat")
    assert pieces[1:] == ["Да."]


@pytest.mark.asyncio
async def test_voice_reply_stays_chat_when_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.voice.hooks import AgentVoiceHooks
    from core.voice.live import VoiceCue

    seen: dict[str, object] = {}

    async def fake_run(*args: object, **kwargs: object):
        del args
        seen["mode"] = kwargs.get("execution_mode")
        yield AssistantDeltaEvent(content="Да.")

    monkeypatch.setattr("core.runtime.executor.run_holix", fake_run)
    hooks = AgentVoiceHooks(object(), profile="default")
    hooks.forced_mode = "chat"
    pieces = [piece async for piece in hooks.reply("привет", "voice", asyncio.Event())]
    assert seen["mode"] == "chat"
    assert pieces[0] == VoiceCue(kind="mode", value="chat")


@pytest.mark.asyncio
async def test_voice_reply_pins_react_when_asked_to_switch(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.voice.hooks import AgentVoiceHooks
    from core.voice.live import VoiceCue

    seen: dict[str, object] = {}

    async def fake_run(*args: object, **kwargs: object):
        del args
        seen["mode"] = kwargs.get("execution_mode")
        yield AssistantDeltaEvent(content="Делаю.")

    monkeypatch.setattr("core.runtime.executor.run_holix", fake_run)
    hooks = AgentVoiceHooks(object(), profile="default")
    hooks.forced_mode = "chat"
    pieces = [
        piece async for piece in hooks.reply("Выполняй в режиме React", "voice", asyncio.Event())
    ]
    assert seen["mode"] == "react"
    assert hooks.forced_mode == "react"
    assert pieces[0] == VoiceCue(kind="mode_pin", value="react")


@pytest.mark.asyncio
async def test_voice_reply_uses_react_for_an_action(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.voice.hooks import AgentVoiceHooks
    from core.voice.live import VoiceCue

    seen: dict[str, object] = {}

    async def fake_run(*args: object, **kwargs: object):
        del args
        seen["mode"] = kwargs.get("execution_mode")
        yield AssistantDeltaEvent(content="Файл создан.")

    async def needs_action(agent: object, utterance: str, conversation_id: str) -> str:
        del agent, conversation_id
        assert "файл" in utterance
        return "react"

    monkeypatch.setattr("core.runtime.executor.run_holix", fake_run)
    monkeypatch.setattr("core.voice.intent.voice_execution_mode", needs_action)
    hooks = AgentVoiceHooks(object(), profile="default")
    pieces = [piece async for piece in hooks.reply("создай файл", "voice", asyncio.Event())]
    assert seen["mode"] == "react"
    assert pieces[0] == VoiceCue(kind="mode", value="react")
    assert pieces[1:] == ["Файл создан."]


def test_voice_mode_parser_and_fallback() -> None:
    assert parse_voice_mode("React.") == "react"
    assert parse_voice_mode("chat") == "chat"
    assert parse_voice_mode("maybe") is None
    assert heuristic_voice_mode("как дела?", []) == "chat"
    assert heuristic_voice_mode("создай заметку", []) == "react"
    history = [{"role": "assistant", "content": "Могу создать файл. Сделать?"}]
    assert heuristic_voice_mode("да", history) == "react"
    assert heuristic_voice_mode("да", [{"role": "assistant", "content": "Хорошего дня."}]) == "chat"
    for utterance in (
        "Найди файл",
        "запусти сервер",
        "сделай страницу",
        "создай заметку",
        "посмотри папку",
    ):
        assert command_voice_mode(utterance) == "react"
    assert command_voice_mode("нужно сделать графику как в GTA 6") == "react"
    assert command_voice_mode("приступай") == "react"
    assert command_voice_mode("надо создать файл") == "react"
    assert command_voice_mode("позвони маме") == "react"
    assert command_voice_mode("сфотографируй стол") == "react"
    for utterance in (
        "Подумай об этом",
        "представь извержение",
        "расскажи про наушники",
        "объясни проще",
    ):
        assert command_voice_mode(utterance) == "chat"
    assert command_voice_mode("расскажи как найти") == "chat"
    assert command_voice_mode("Выполняй") == "react"
    assert command_voice_mode("Продолжай") == "react"
    assert explicit_voice_mode("Выполняй в режиме React") == "react"
    assert explicit_voice_mode("Выполняй действие в режиме действия") == "react"
    assert explicit_voice_mode("переключись на разговор") == "chat"
    assert explicit_voice_mode("Ты работаешь?") is None
    assert command_voice_mode("подумай и найди файл") == "react"
    assert command_voice_mode("Он не выглядит как пистолет дорисуй его") == "react"
    assert command_voice_mode("ты опять не делаешь") == "react"
    assert command_voice_mode("Кувшин должен поднимать девушка и выливать масло") == "react"
    assert command_voice_mode("расскажи почему он не выглядит") == "chat"
    assert command_voice_mode("Ты работаешь?") is None


@pytest.mark.asyncio
async def test_classifier_uses_the_model_reply() -> None:
    from core.voice.intent import voice_execution_mode

    class _Completions:
        def __init__(self) -> None:
            self.prompt = ""

        async def create(self, **kwargs: object) -> SimpleNamespace:
            message = kwargs["messages"]
            assert isinstance(message, list)
            self.prompt = str(message[1]["content"])
            reply = SimpleNamespace(content="react")
            return SimpleNamespace(choices=[SimpleNamespace(message=reply)])

    completions = _Completions()
    agent = SimpleNamespace(
        model="dialogue",
        client=SimpleNamespace(chat=SimpleNamespace(completions=completions)),
        memory=None,
    )
    mode = await voice_execution_mode(agent, "ну и что дальше", "voice")
    assert mode == "react"
    assert "ну и что дальше" in completions.prompt


@pytest.mark.asyncio
async def test_action_and_chat_commands_skip_the_model() -> None:
    from core.voice.intent import voice_execution_mode

    class _Completions:
        async def create(self, **kwargs: object) -> SimpleNamespace:
            del kwargs
            raise AssertionError("a known command does not ask the model")

    agent = SimpleNamespace(
        model="dialogue",
        client=SimpleNamespace(chat=SimpleNamespace(completions=_Completions())),
        memory=None,
    )
    assert await voice_execution_mode(agent, "Найди файл Взрыв", "voice") == "react"
    assert await voice_execution_mode(agent, "Расскажи про вулкан", "voice") == "chat"
    assert (
        await voice_execution_mode(agent, "нужно сделать графику как в GTA 6", "voice") == "react"
    )
    assert await voice_execution_mode(agent, "приступай", "voice") == "react"
    assert await voice_execution_mode(agent, "расскажи как сделать", "voice") == "chat"
    assert await voice_execution_mode(agent, "Выполняй", "voice") == "react"
    assert await voice_execution_mode(agent, "Выполняй в режиме React", "voice") == "react"
