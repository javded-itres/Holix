"""
Unified Agent Execution Engine (Variant B - Phase 0)

This module contains the single source of truth for Holix agent reasoning.

Both classic (AgentLoop) and streaming (StreamingAgentLoop) paths now delegate
to the event-driven generator defined here.

Goals achieved:
- No more massive duplication between loop.py and loop_streaming.py
- All events are emitted from one place
- Easy to add real token streaming
- Clean separation: execution logic vs adapters
"""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncGenerator
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from core.context import ContextManager

logger = logging.getLogger(__name__)

from openai import AsyncOpenAI

from config import settings
from core.agent_events import (
    AgentEvent,
    AssistantDeltaEvent,
    ErrorEvent,
    FinalResponseEvent,
    MaxStepsExtendedEvent,
    MaxStepsReachedEvent,
    ThinkingEvent,
    ToolCallErrorEvent,
    ToolCallResultEvent,
    ToolCallStartEvent,
)
from core.llm.tool_calls import normalize_model_tool_calls, schema_tool_names
from core.prompt_builder import build_system_prompt, tools_prompt_policy


async def run_agent_loop(
    agent,
    user_input: str,
    conversation_id: str = "default",
    *,
    stream: bool = False,
) -> AsyncGenerator[AgentEvent, None]:
    """
    Single unified event-driven agent execution loop.

    This is the core of the agent. All reasoning, tool use, and self-improvement
    happens here.

    Args:
        agent: The HolixAgent instance (must have memory, skills, tools, client, etc.)
        user_input: The user's message
        conversation_id: Conversation identifier for memory
        stream: If True, uses LLM streaming and yields AssistantDeltaEvent chunks.
                If False, uses regular non-streaming calls (classic behavior).

    Yields:
        AgentEvent objects (Thinking, ToolCall*, AssistantDelta, FinalResponse, etc.)
    """
    # ------------------------------------------------------------------
    # 1. Common setup (shared with LangGraph via prepare_session)
    # ------------------------------------------------------------------
    from core.runtime.session import prepare_session

    messages, _was_compressed = await prepare_session(agent, user_input, conversation_id)

    # Skill catalog stays out of the prompt (skill_search, then skill_view).
    agent_slot = getattr(agent, "agent_slot", "main")
    skills_formatted = agent.skills.skills_prompt_block(user_input, agent_slot=agent_slot)

    # Retrieve relevant memories from past conversations
    relevant_memories = ""
    try:
        memories = await agent.memory.search(
            query=user_input,
            top_k=3,
            conversation_id=None,  # Search across ALL conversations
        )
        # Other sessions only — current chat is already in messages.
        # Skip compress-summaries (they are re-injected from history).
        if memories:
            memory_parts = []
            for mem in memories:
                meta = mem.get("metadata", {})
                mem_conv = meta.get("conversation_id", "")
                mem_type = meta.get("type", "")
                mem_role = meta.get("role", "")
                if mem_conv == conversation_id or mem_type == "context_compression":
                    continue
                source = f"session {mem_conv[:8]}" if mem_conv else "unknown"
                if mem_role == "system":
                    source = f"system note ({source})"
                distance = mem.get("distance")
                relevance = f" (relevance: {1 - distance:.2f})" if distance is not None else ""
                snippet = (mem.get("content") or "")[:240]
                memory_parts.append(f"[{source}{relevance}]: {snippet}")
                if len(memory_parts) >= 3:
                    break

            if memory_parts:
                relevant_memories = "\n".join(memory_parts)
    except Exception as e:
        logger.warning(f"Memory search failed: {e}")

    # Build system prompt
    tools_desc = tools_prompt_policy()
    agent_config = getattr(agent, "config", None)
    profile_name = getattr(agent_config, "profile_name", None)
    persona_name = getattr(agent, "studio_agent_type", None)
    persona_prompt = getattr(agent, "studio_persona_prompt", None)
    if persona_name in (None, "", "main"):
        persona_name = None
        persona_prompt = None
    system_prompt = build_system_prompt(
        tools_description=tools_desc,
        active_skills=[],
        skills_formatted=skills_formatted,
        relevant_memories=relevant_memories,
        profile_name=profile_name,
        workspace_root=getattr(agent_config, "workspace_root", None),
        workspace_jail_enabled=getattr(agent_config, "workspace_jail_enabled", None),
        persona_name=persona_name,
        persona_prompt=persona_prompt,
        allow_adult_content=bool(getattr(agent_config, "allow_adult_content", False)),
    )

    # ------------------------------------------------------------------
    # 2. Main reasoning loop
    # ------------------------------------------------------------------
    step_count = 0
    max_steps = getattr(agent_config, "max_steps", settings.max_steps)
    base_max_steps = int(max_steps or 0)
    step_budget_extensions = 0
    step_budget_user_extensions = 0
    model = getattr(agent, "model", settings.model)
    temperature = getattr(agent_config, "temperature", settings.temperature)
    client: AsyncOpenAI = agent.client
    agent_slot = getattr(agent, "agent_slot", "main")
    model_manager = getattr(agent, "model_manager", None)
    primary_override = getattr(agent, "active_model_config", None)

    def _on_fallback_switch(cfg) -> None:
        if hasattr(agent, "set_active_model_config"):
            agent.set_active_model_config(cfg)
            nonlocal client, model
            client = agent.client
            model = agent.model

    # Initial thinking signal
    yield ThinkingEvent(
        message="Holix is thinking...",
        conversation_id=conversation_id,
    )

    from core.runtime.step_budget import step_limit_hit

    while True:
        while not step_limit_hit(step_count, max_steps):
            step_count += 1
            live = getattr(agent, "active_model_config", None)
            if live is not None:
                live_model = str(getattr(live, "model", "") or "").strip()
                if live_model:
                    model = live_model
                    primary_override = live
                live_client = getattr(agent, "client", None)
                if live_client is not None:
                    client = live_client

            # Build API messages: system prompt + recent messages
            # Use context_manager to determine how many messages fit, or fallback to last 20
            if hasattr(agent, "context_manager") and agent.context_manager:
                # Context-aware message selection: fit as many messages as possible
                # while staying within the context window (minus system prompt tokens)
                api_messages = _build_api_messages(system_prompt, messages, agent.context_manager)
            else:
                # Legacy fallback: just last 20 messages
                from core.llm.api_messages import prepare_conversation_for_llm

                api_messages = [
                    {"role": "system", "content": system_prompt}
                ] + prepare_conversation_for_llm(messages[-20:])

            try:
                if stream:
                    # ==================== STREAMING PATH ====================
                    from core.models.completion_options import with_provider_completion_options
                    from core.models.fallback import run_with_provider_fallback

                    if model_manager:
                        stream_response = await run_with_provider_fallback(
                            model_manager,
                            agent_name=agent_slot,
                            primary_override=primary_override,
                            on_switch=_on_fallback_switch,
                            factory=lambda cfg, llm_client: llm_client.chat.completions.create(
                                model=cfg.model,
                                **with_provider_completion_options(
                                    cfg,
                                    {
                                        "messages": api_messages,
                                        "tools": agent.tools.get_schemas(for_agent_slot=agent_slot),
                                        "tool_choice": "auto",
                                        "temperature": temperature,
                                        "stream": True,
                                    },
                                ),
                            ),
                        )
                    else:
                        stream_response = await client.chat.completions.create(
                            model=model,
                            messages=api_messages,
                            tools=agent.tools.get_schemas(),
                            tool_choice="auto",
                            temperature=temperature,
                            stream=True,
                        )

                    current_content = ""
                    tool_calls_dict: dict[int, dict[str, Any]] = {}

                    async for chunk in stream_response:
                        delta = chunk.choices[0].delta

                        # --- Content streaming ---
                        if delta.content:
                            current_content += delta.content
                            yield AssistantDeltaEvent(
                                content=delta.content,
                                accumulated=current_content,
                                conversation_id=conversation_id,
                            )

                        # --- Tool call streaming (accumulate deltas) ---
                        if delta.tool_calls:
                            for tc_delta in delta.tool_calls:
                                idx = tc_delta.index
                                if idx not in tool_calls_dict:
                                    tool_calls_dict[idx] = {
                                        "id": "",
                                        "type": "function",
                                        "function": {"name": "", "arguments": ""},
                                    }

                                if tc_delta.id:
                                    tool_calls_dict[idx]["id"] = tc_delta.id
                                if tc_delta.function:
                                    if tc_delta.function.name:
                                        tool_calls_dict[idx]["function"]["name"] = (
                                            tc_delta.function.name
                                        )
                                    if tc_delta.function.arguments:
                                        tool_calls_dict[idx]["function"]["arguments"] += (
                                            tc_delta.function.arguments
                                        )

                        finish_reason = chunk.choices[0].finish_reason
                        has_stream_tools = bool(tool_calls_dict) and any(
                            (tc.get("function") or {}).get("name", "").strip()
                            for tc in tool_calls_dict.values()
                        )

                        if finish_reason == "stop" and not has_stream_tools:
                            # Final answer arrived via streaming
                            final_response = current_content or "No response generated"

                            # Save assistant message
                            assistant_msg = {"role": "assistant", "content": final_response}
                            messages.append(assistant_msg)
                            await agent.memory.save_message(
                                conversation_id, "assistant", final_response
                            )

                            yield FinalResponseEvent(
                                content=final_response,
                                steps_taken=step_count,
                                conversation_id=conversation_id,
                            )

                            await _maybe_self_improve(
                                agent, conversation_id, messages, final_response
                            )
                            return

                        elif finish_reason == "tool_calls" or (
                            finish_reason == "stop" and has_stream_tools
                        ):
                            # Tool calls arrived via streaming (some providers use finish_reason=stop)
                            tool_calls = normalize_model_tool_calls(
                                list(tool_calls_dict.values()),
                                schema_tool_names(
                                    agent.tools.get_schemas(for_agent_slot=agent_slot)
                                ),
                            )
                            assistant_msg = {
                                "role": "assistant",
                                "content": current_content,
                                "tool_calls": tool_calls,
                            }
                            messages.append(assistant_msg)

                            # Execute tools
                            for tc_data in tool_calls:
                                tool_name = tc_data["function"]["name"]

                                # Create a minimal tool call object compatible with execute()
                                class _ToolCall:
                                    def __init__(self, data):
                                        self.id = data.get("id", "")
                                        self.type = data.get("type", "function")
                                        self.function = type(
                                            "obj",
                                            (object,),
                                            {
                                                "name": data["function"]["name"],
                                                "arguments": data["function"]["arguments"],
                                            },
                                        )()

                                tool_call_obj = _ToolCall(tc_data)

                                yield ToolCallStartEvent(
                                    tool_name=tool_name,
                                    tool_id=tool_call_obj.id,
                                    arguments_raw=tc_data["function"]["arguments"],
                                    conversation_id=conversation_id,
                                )

                                start = time.time()
                                try:
                                    result = await agent.tools.execute(
                                        tool_call_obj,
                                        conversation_id=conversation_id,
                                        memory=agent.memory,
                                    )
                                    duration = (time.time() - start) * 1000

                                    yield ToolCallResultEvent(
                                        tool_name=tool_name,
                                        tool_id=tool_call_obj.id,
                                        result=result,
                                        duration_ms=duration,
                                        conversation_id=conversation_id,
                                    )
                                except Exception as tool_err:
                                    yield ToolCallErrorEvent(
                                        tool_name=tool_name,
                                        tool_id=tool_call_obj.id,
                                        error=str(tool_err),
                                        conversation_id=conversation_id,
                                    )
                                    result = f"Error: {tool_err}"

                                from core.memory.tool_content import (
                                    truncate_tool_content_for_graph,
                                    truncate_tool_content_for_memory,
                                )

                                graph_result = truncate_tool_content_for_graph(
                                    result if isinstance(result, str) else str(result)
                                )
                                tool_msg = {
                                    "role": "tool",
                                    "tool_call_id": tool_call_obj.id,
                                    "content": graph_result,
                                }
                                messages.append(tool_msg)
                                await agent.memory.save_message(
                                    conversation_id,
                                    "tool",
                                    truncate_tool_content_for_memory(
                                        result if isinstance(result, str) else str(result)
                                    ),
                                    metadata={"tool_name": tool_name},
                                )

                            # Continue to next reasoning step with tool results
                            break  # exit the async for chunk loop

                else:
                    # ==================== NON-STREAMING PATH ====================
                    from core.models.fallback import chat_completions_with_fallback

                    if model_manager:
                        response = await chat_completions_with_fallback(
                            model_manager,
                            agent_name=agent_slot,
                            primary_override=primary_override,
                            on_switch=_on_fallback_switch,
                            messages=api_messages,
                            tools=agent.tools.get_schemas(for_agent_slot=agent_slot),
                            tool_choice="auto",
                            temperature=temperature,
                        )
                    else:
                        response = await client.chat.completions.create(
                            model=model,
                            messages=api_messages,
                            tools=agent.tools.get_schemas(for_agent_slot=agent_slot),
                            tool_choice="auto",
                            temperature=temperature,
                        )

                    message = response.choices[0].message
                    msg_dict = {"role": "assistant", "content": message.content or ""}

                    if message.tool_calls:
                        tool_calls = normalize_model_tool_calls(
                            [
                                {
                                    "id": tc.id,
                                    "type": tc.type,
                                    "function": {
                                        "name": tc.function.name,
                                        "arguments": tc.function.arguments,
                                    },
                                }
                                for tc in message.tool_calls
                            ],
                            schema_tool_names(agent.tools.get_schemas(for_agent_slot=agent_slot)),
                        )
                        msg_dict["tool_calls"] = tool_calls
                        messages.append(msg_dict)

                        for tc_data in tool_calls:
                            tool_name = tc_data["function"]["name"]
                            tool_id = tc_data.get("id", "")
                            args_raw = tc_data["function"]["arguments"]
                            tool_call = type(
                                "_NormalizedToolCall",
                                (),
                                {
                                    "id": tool_id,
                                    "type": tc_data.get("type", "function"),
                                    "function": type(
                                        "obj",
                                        (),
                                        {"name": tool_name, "arguments": args_raw},
                                    )(),
                                },
                            )()

                            yield ToolCallStartEvent(
                                tool_name=tool_name,
                                tool_id=tool_id,
                                arguments_raw=args_raw,
                                conversation_id=conversation_id,
                            )

                            start = time.time()
                            try:
                                result = await agent.tools.execute(
                                    tool_call,
                                    conversation_id=conversation_id,
                                    memory=agent.memory,
                                )
                                duration = (time.time() - start) * 1000

                                yield ToolCallResultEvent(
                                    tool_name=tool_name,
                                    tool_id=tool_id,
                                    result=result,
                                    duration_ms=duration,
                                    conversation_id=conversation_id,
                                    truncated=len(result) > 200,
                                )
                            except Exception as tool_err:
                                yield ToolCallErrorEvent(
                                    tool_name=tool_name,
                                    tool_id=tool_id,
                                    error=str(tool_err),
                                    conversation_id=conversation_id,
                                )
                                result = f"Error: {tool_err}"

                            from core.memory.tool_content import (
                                truncate_tool_content_for_graph,
                                truncate_tool_content_for_memory,
                            )

                            graph_result = truncate_tool_content_for_graph(
                                result if isinstance(result, str) else str(result)
                            )
                            tool_msg = {
                                "role": "tool",
                                "tool_call_id": tool_call.id,
                                "content": graph_result,
                            }
                            messages.append(tool_msg)
                            await agent.memory.save_message(
                                conversation_id,
                                "tool",
                                truncate_tool_content_for_memory(
                                    result if isinstance(result, str) else str(result)
                                ),
                                metadata={"tool_name": tool_name},
                            )

                        continue  # next reasoning iteration

                    else:
                        # Final answer (non-streaming)
                        final_response = message.content or "No response generated"
                        messages.append(msg_dict)

                        await agent.memory.save_message(
                            conversation_id, "assistant", final_response
                        )

                        yield FinalResponseEvent(
                            content=final_response,
                            steps_taken=step_count,
                            conversation_id=conversation_id,
                        )

                        await _maybe_self_improve(agent, conversation_id, messages, final_response)
                        return

            except Exception as e:
                yield ErrorEvent(
                    error=f"Error during agent step: {str(e)}",
                    error_type="execution",
                    recoverable=False,
                    conversation_id=conversation_id,
                )
                return

        # Inner budget exhausted — health-check before hard stop
        from core.runtime.step_budget import StepBudgetPolicy, evaluate_step_budget

        decision = evaluate_step_budget(
            step_count=step_count,
            max_steps=max_steps,
            extensions_used=step_budget_extensions,
            messages=messages,
            task=str(user_input or "")[:2000],
            policy=StepBudgetPolicy.from_config(agent_config),
            base_max_steps=base_max_steps,
        )
        if decision.extend:
            prev_max = max_steps
            max_steps = decision.new_max_steps
            step_budget_extensions = decision.extensions_used
            yield MaxStepsExtendedEvent(
                max_steps=max_steps,
                previous_max_steps=prev_max,
                extra_steps=decision.extra_steps,
                extensions=step_budget_extensions,
                reason=decision.reason,
                conversation_id=conversation_id,
            )
            yield ThinkingEvent(
                message=(
                    f"Step budget extended by {decision.extra_steps} "
                    f"(now max {max_steps}): still working"
                ),
                conversation_id=conversation_id,
            )
            continue

        from core.presenters.final_content import step_limit_aborted_message
        from core.runtime.step_budget import StepBudgetDecision, apply_extension
        from core.runtime.step_budget_pause import ask_continue_or_abort, can_ask_user

        policy = StepBudgetPolicy.from_config(agent_config)
        if can_ask_user(
            agent,
            conversation_id=conversation_id,
            user_used=step_budget_user_extensions,
            policy=policy,
        ):
            choice = await ask_continue_or_abort(
                agent=agent,
                conversation_id=conversation_id,
                step_count=step_count,
                max_steps=max_steps,
                extra_steps=policy.extend_by,
                user_used=step_budget_user_extensions,
                user_max=policy.user_max_extensions,
                reason=decision.reason,
            )
            if choice == "continue":
                extra = policy.extend_by
                user_decision = StepBudgetDecision(
                    extend=True,
                    reason=(
                        f"user continue; +{extra} steps "
                        f"({step_count}/{max_steps} → max {max_steps + extra})"
                    ),
                    status="working",
                    extra_steps=extra,
                    new_max_steps=max_steps + extra,
                    extensions_used=step_budget_extensions,
                    user_extensions_used=step_budget_user_extensions + 1,
                    from_user=True,
                )
                prev_max = max_steps
                max_steps = user_decision.new_max_steps
                step_budget_user_extensions = user_decision.user_extensions_used
                patched = apply_extension(
                    {"conversation_id": conversation_id, "messages": messages},
                    {"step_count": step_count, "messages": messages},
                    user_decision,
                    agent=None,
                    previous_max_steps=prev_max,
                )
                messages = list(patched.get("messages") or messages)
                yield MaxStepsExtendedEvent(
                    max_steps=max_steps,
                    previous_max_steps=prev_max,
                    extra_steps=user_decision.extra_steps,
                    extensions=step_budget_user_extensions,
                    reason=user_decision.reason,
                    conversation_id=conversation_id,
                )
                yield ThinkingEvent(
                    message=(
                        f"Step budget extended by {user_decision.extra_steps} "
                        f"(now max {max_steps}): still working"
                    ),
                    conversation_id=conversation_id,
                )
                continue

        timeout_msg = step_limit_aborted_message(max_steps)
        if decision.reason:
            timeout_msg = f"{timeout_msg} {decision.reason}"
        yield FinalResponseEvent(
            content=timeout_msg,
            steps_taken=step_count,
            conversation_id=conversation_id,
        )
        yield MaxStepsReachedEvent(
            max_steps=max_steps,
            conversation_id=conversation_id,
        )
        await agent.memory.save_message(conversation_id, "assistant", timeout_msg)
        return


async def _maybe_self_improve(
    agent,
    conversation_id: str,
    messages: list[dict[str, Any]],
    final_response: str,
) -> None:
    """Internal helper for self-improvement (skill creation) and LTM auto-summarization."""
    try:
        from core.skills.self_improve import maybe_propose_skill

        await maybe_propose_skill(agent, conversation_id, messages, final_response)

    except Exception as e:
        if hasattr(agent, "emit"):
            agent.emit(
                ErrorEvent(
                    error=str(e),
                    error_type="self_improvement",
                    recoverable=True,
                    conversation_id=conversation_id,
                )
            )

    # Auto-summarize conversation into episodic memory (LTM)
    if settings.auto_summarize_conversations and hasattr(
        agent.memory, "auto_summarize_conversation"
    ):
        try:
            await agent.memory.auto_summarize_conversation(
                conversation_id=conversation_id,
                messages=messages,
                llm_client=agent.client,
                model=agent.model,
            )
        except Exception as e:
            logger.warning(f"Auto-summarization failed for {conversation_id}: {e}")


def _build_api_messages(
    system_prompt: str,
    messages: list[dict[str, Any]],
    context_manager: ContextManager,
) -> list[dict[str, Any]]:
    """Build the API message list, fitting as many recent messages as possible
    within the context window.

    Strategy: start from the most recent messages and work backwards,
    including messages until we'd exceed the context window (minus system prompt overhead).

    Args:
        system_prompt: The system prompt string.
        messages: Full conversation message list.
        context_manager: ContextManager instance for token counting.

    Returns:
        List of messages for the API call, starting with the system prompt.
    """
    from core.llm.api_messages import prepare_conversation_for_llm

    system_msg = {"role": "system", "content": system_prompt}
    history = prepare_conversation_for_llm(messages)
    system_tokens = context_manager.token_counter.count_message_tokens([system_msg])
    if hasattr(context_manager, "note_system_prompt_tokens"):
        context_manager.note_system_prompt_tokens(system_tokens)

    # Reserve buffer for model's response and tool overhead
    response_reserve = 2048
    available_tokens = context_manager.context_window - system_tokens - response_reserve

    if available_tokens <= 0:
        # Extremely small context window — just send system prompt
        return [system_msg]

    # Greedily include messages from the end
    selected = []
    running_tokens = 0

    for msg in reversed(history):
        msg_tokens = context_manager.token_counter.count_message_tokens([msg])
        if running_tokens + msg_tokens > available_tokens:
            break
        selected.append(msg)
        running_tokens += msg_tokens

    # Reverse back to chronological order
    selected.reverse()
    from core.llm.api_messages import finalize_api_messages

    return [system_msg] + finalize_api_messages(selected)
