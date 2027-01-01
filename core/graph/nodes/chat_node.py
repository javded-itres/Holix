"""One-turn chat. No tools and no ReAct loop. Reflexion may ask for another pass."""

from __future__ import annotations

import logging
import time
from typing import Any

from langchain_core.runnables import RunnableConfig

from core.agent_events import AssistantDeltaEvent
from core.graph.state import HolixGraphState, get_agent_from_config
from core.llm.response_text import resolve_assistant_text, stream_delta_parts
from core.profile.soul import format_soul_block, profile_name_from_agent

logger = logging.getLogger(__name__)

_DIALOGUE = (
    "Live dialogue. Answer the caller directly in this one turn. "
    "Do not call tools, do not plan tool use, and do not say you are about to look something up."
)


def dialogue_system_prompt(agent: object) -> str:
    """Soul plus a short dialogue rule. The tool catalog stays out of this turn."""
    profile = profile_name_from_agent(agent)
    soul = format_soul_block(profile).strip()
    base = f"{soul}\n\n{_DIALOGUE}" if soul else _DIALOGUE
    try:
        from core.memory.core_block import format_memory_preamble

        preamble = format_memory_preamble(profile).strip()
    except Exception:
        preamble = ""
    if preamble:
        base = f"{base}\n\n{preamble}"
    try:
        from core.tools.execution_context import get_agent_persona

        persona = get_agent_persona().strip()
    except Exception:
        persona = ""
    if persona:
        from core.prompt_builder import format_agent_role_block

        base = f"{format_agent_role_block(persona)}\n\n{base}"
    return base


async def chat_node(state: HolixGraphState, config: RunnableConfig) -> dict:
    """Stream one assistant reply and store it. Tools are not offered to the model."""
    agent = get_agent_from_config(config)
    conversation_id = str(state.get("conversation_id") or "default")
    messages = list(state.get("messages") or [])
    if agent is None:
        return {
            "messages": messages,
            "step_count": 1,
            "is_final": True,
            "final_response": "",
            "tool_calls": [],
        }

    from core.graph.nodes.react_node import (
        _build_api_messages,
        _iter_stream_chunks,
        _llm_max_tokens,
        _llm_step_timeout_s,
    )
    from core.llm.usage import emit_llm_call_usage, resolve_usage, usage_dict_from_stream_chunk

    system_prompt = dialogue_system_prompt(agent)
    context_manager = getattr(agent, "context_manager", None)
    if context_manager is not None:
        api_messages = _build_api_messages(system_prompt, messages, context_manager)
    else:
        from core.llm.api_messages import prepare_conversation_for_llm

        api_messages = [{"role": "system", "content": system_prompt}]
        api_messages.extend(prepare_conversation_for_llm(messages))

    cfg = getattr(agent, "config", None)
    temperature = getattr(cfg, "temperature", None)
    if temperature is None:
        from config import settings

        temperature = settings.temperature
    model_manager = getattr(agent, "model_manager", None)
    agent_slot = getattr(agent, "agent_slot", "main") or "main"
    model = str(getattr(agent, "model", "") or "")
    max_tokens = _llm_max_tokens(agent, model_manager, agent_slot, state)
    timeout_s = _llm_step_timeout_s(agent)
    kwargs: dict[str, Any] = {
        "messages": api_messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": True,
        "stream_options": {"include_usage": True},
    }

    async def _create(llm_client: Any, model_name: str, model_cfg: Any = None) -> Any:
        from core.models.completion_options import with_provider_completion_options

        call_kwargs = dict(kwargs)
        if model_cfg is not None:
            call_kwargs = with_provider_completion_options(model_cfg, kwargs)
        try:
            return await llm_client.chat.completions.create(model=model_name, **call_kwargs)
        except TypeError:
            call_kwargs.pop("stream_options", None)
            return await llm_client.chat.completions.create(model=model_name, **call_kwargs)
        except Exception as exc:
            if "stream_options" in call_kwargs and "stream_options" in str(exc).lower():
                call_kwargs.pop("stream_options", None)
                return await llm_client.chat.completions.create(model=model_name, **call_kwargs)
            raise

    async def _open() -> Any:
        if model_manager is not None:
            from core.models.fallback import run_with_provider_fallback

            def _on_switch(switched: Any) -> None:
                if hasattr(agent, "set_active_model_config"):
                    agent.set_active_model_config(switched)

            return await run_with_provider_fallback(
                model_manager,
                agent_name=agent_slot,
                primary_override=getattr(agent, "active_model_config", None),
                on_switch=_on_switch,
                factory=lambda model_cfg, llm_client: _create(
                    llm_client, model_cfg.model, model_cfg
                ),
            )
        client = getattr(agent, "client", None)
        if client is None:
            raise RuntimeError("Chat mode has no model client")
        return await _create(client, model)

    started = time.monotonic()
    content = ""
    reasoning = ""
    finish_reason: str | None = None
    stream_usage: dict[str, int] | None = None
    try:
        stream = await _open()
        async for chunk in _iter_stream_chunks(stream, timeout_s):
            chunk_usage = usage_dict_from_stream_chunk(chunk)
            if chunk_usage:
                stream_usage = chunk_usage
            choices = getattr(chunk, "choices", None)
            if not choices:
                continue
            delta = choices[0].delta
            content_delta, reasoning_delta = stream_delta_parts(delta)
            if content_delta:
                content += content_delta
                if hasattr(agent, "emit"):
                    agent.emit(
                        AssistantDeltaEvent(
                            content=content_delta,
                            accumulated=content,
                            conversation_id=conversation_id,
                        )
                    )
            if reasoning_delta:
                reasoning += reasoning_delta
            reason = getattr(choices[0], "finish_reason", None)
            if reason:
                finish_reason = reason
    except Exception:
        logger.exception("Dialogue chat turn failed")
        raise

    profile = profile_name_from_agent(agent)
    final_response = resolve_assistant_text(
        content=content,
        reasoning_content=reasoning,
        finish_reason=finish_reason,
        model=model,
        profile_name=profile,
    ).strip()
    if final_response:
        messages.append({"role": "assistant", "content": final_response})
        memory = getattr(agent, "memory", None)
        save = getattr(memory, "save_message", None)
        if save is not None:
            await save(conversation_id, "assistant", final_response)
    usage = resolve_usage(
        messages=api_messages,
        completion_text=final_response or content or reasoning,
        model=model,
        stream_usage=stream_usage,
    )
    emit_llm_call_usage(
        agent,
        model=model,
        step=1,
        conversation_id=conversation_id,
        usage=usage,
        duration_ms=(time.monotonic() - started) * 1000.0,
        finish_reason=finish_reason,
        estimated=stream_usage is None,
        operation_name="chat",
    )
    return {
        "messages": messages,
        "step_count": 1,
        "is_final": True,
        "final_response": final_response,
        "tool_calls": [],
    }
