from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from dishka import AsyncContainer

    from core.models.manager import ModelConfig

from openai import AsyncOpenAI

from core.agent_events import (
    AgentEvent,
    AgentEventBus,
    EventContext,
    EventHandler,
    ThinkingEvent,
    wire_default_monitoring,
)
from core.context import DEFAULT_CONTEXT_WINDOW, ContextCompressor, ContextManager, TokenCounter
from core.di.runtime_config import HolixRuntimeConfig
from core.loop import AgentLoop
from core.memory.facade import MemoryFacade
from core.models.client_factory import create_openai_client
from core.runtime.background_process import BackgroundProcessRegistry
from core.search.engine import SearchEngine
from core.skills.manager import SkillsManager
from core.tools.registry import ToolRegistry


class HolixAgent:
    """Main Holix Agent - A self-improving AI agent with memory and skills.

    The agent is now event-aware. You can subscribe to rich structured events
    (tool calls, deltas, self-improvement, errors, etc.) instead of relying on
    console output from the core.

    When use_langgraph=True (default), the agent delegates execution to a
    LangGraph StateGraph. Otherwise, it falls back to the legacy AgentLoop.
    """

    def __init__(
        self,
        config: HolixRuntimeConfig | None = None,
        event_bus: AgentEventBus | None = None,
        event_listeners: list[EventHandler] | None = None,
        *,
        client: AsyncOpenAI | None = None,
        memory: MemoryFacade | None = None,
        skills: SkillsManager | None = None,
        tools: ToolRegistry | None = None,
        token_counter: TokenCounter | None = None,
        compressor: ContextCompressor | None = None,
        context_manager: ContextManager | None = None,
        background_process_registry: BackgroundProcessRegistry | None = None,
        search_engine: SearchEngine | None = None,
        di_container: AsyncContainer | None = None,
        # Legacy overrides (merged into config when config is omitted)
        model: str | None = None,
        base_url: str | None = None,
        api_key: str | None = None,
        temperature: float | None = None,
        max_steps: int | None = None,
        enable_monitoring: bool = True,
        allow_defaults: bool = True,
    ):
        """Initialize the Holix agent.

        Production code should construct the agent via Dishka
        (``core.di.create_agent`` / ``create_holix_agent``) with all services
        injected and ``allow_defaults=False``. Unit tests may pass
        ``allow_defaults=True`` (default) for convenience.
        """
        base_config = config or HolixRuntimeConfig.from_settings()
        self.config = base_config.with_overrides(
            model=model,
            base_url=base_url,
            api_key=api_key,
            temperature=temperature,
            max_steps=max_steps,
        )

        self.model = self.config.model
        if client is not None:
            self.client = client
        elif allow_defaults:
            self.client = create_openai_client(
                base_url=self.config.base_url,
                api_key=self.config.api_key,
                metadata=self.config.provider_metadata or None,
            )
        else:
            raise TypeError("HolixAgent requires client when allow_defaults=False")

        if event_bus is not None:
            self.events = event_bus
        elif allow_defaults:
            self.events = AgentEventBus(name="Holix")
        else:
            raise TypeError("HolixAgent requires event_bus when allow_defaults=False")
        if event_listeners:
            for listener in event_listeners:
                self.events.subscribe(listener)
        try:
            from core.runtime.agent_tasks import bind_agent_task_bus

            bind_agent_task_bus(self.events)
        except Exception:
            pass

        if enable_monitoring:
            wire_default_monitoring(self.events)
        try:
            from core.runtime.trajectory import attach_trajectory_logger

            attach_trajectory_logger(self)
        except Exception:
            pass

        def _req(name: str, value: Any, factory):
            if value is not None:
                return value
            if allow_defaults:
                return factory()
            raise TypeError(f"HolixAgent requires {name} when allow_defaults=False")

        self.memory = _req("memory", memory, lambda: MemoryFacade(self.config))
        self.skills = _req("skills", skills, lambda: SkillsManager(self.config))
        self.tools = _req(
            "tools",
            tools,
            lambda: ToolRegistry(
                workspace_root=self.config.workspace_root,
                workspace_jail_enabled=self.config.workspace_jail_enabled,
                profile_name=self.config.profile_name,
                include_product_hosts=bool(getattr(self.config, "product_hosts", True)),
            ),
        )
        from core.extensions.cycle import AgentCycle

        self.cycle = AgentCycle()
        self.extensions_to_register: tuple[Any, ...] = ()
        if hasattr(self.tools, "bind_cycle"):
            self.tools.bind_cycle(self.cycle)
        self.loop = AgentLoop(self)

        context_window = self._resolve_context_window(self.config.context_window)
        self.token_counter = _req(
            "token_counter", token_counter, lambda: TokenCounter(model=self.model)
        )
        from core.llm.side_model import resolve_small_model

        side_model = resolve_small_model(self.model)
        self.compressor = _req(
            "compressor",
            compressor,
            lambda: ContextCompressor(
                client=self.client,
                model=side_model,
                token_counter=self.token_counter,
            ),
        )
        self.context_manager = _req(
            "context_manager",
            context_manager,
            lambda: ContextManager(
                context_window=context_window,
                token_counter=self.token_counter,
                compressor=self.compressor,
                event_bus=self.events,
            ),
        )
        self.background_processes = _req(
            "background_process_registry",
            background_process_registry,
            BackgroundProcessRegistry,
        )
        self.search = _req("search_engine", search_engine, SearchEngine)
        self._di_container = di_container
        self._action_guard = None
        self._plan_review_guard = None

        self._graph = None
        self._use_langgraph = self.config.use_langgraph
        self._execution_mode_last: str | None = None
        self._subagent_manager = None
        self._initialized = False
        self._event_context: EventContext | None = None
        self.agent_slot: str = "main"
        self._active_model_config: ModelConfig | None = None
        self._model_manager = None

    @property
    def active_model_config(self) -> ModelConfig | None:
        """Session-level model override from set_active_model_config, if any."""
        return self._active_model_config

    @property
    def model_manager(self):
        """Lazy ModelManager for provider routing and fallbacks."""
        if self._model_manager is None:
            from core.models.manager import ModelManager
            from core.profile import ProfileManager

            profile_name = getattr(self.config, "profile_name", "default") or "default"
            self._model_manager = ModelManager(ProfileManager().load_profile(profile_name))
        return self._model_manager

    def invalidate_model_manager(self) -> None:
        """Drop cached profile routing (after config reload)."""
        self._model_manager = None

    @property
    def graph(self):
        """Lazy-compiled LangGraph execution graph."""
        if self._graph is None:
            from core.graph.builder import build_holix_graph

            mode = self._execution_mode_last or self.config.execution_mode
            self._graph = build_holix_graph(
                agent=self,
                execution_mode=mode,
            )
            self._execution_mode_last = mode
        return self._graph

    @property
    def subagents(self):
        """Lazy-initialized SubAgentManager for spawning sub-agents."""
        if self._subagent_manager is None:
            from core.subagents.manager import SubAgentManager

            self._subagent_manager = SubAgentManager(self)
        return self._subagent_manager

    def _resolve_context_window(self, explicit: int) -> int:
        if explicit and explicit > 0:
            return explicit
        return DEFAULT_CONTEXT_WINDOW

    def set_active_model_config(
        self,
        model_config: ModelConfig,
        *,
        model_slot_id: str | None = None,
    ) -> None:
        """Switch LLM client/model for subsequent runs (session-level override)."""
        from core.models.manager import ModelConfig
        from core.skills.assignments import normalize_skill_agent_slot

        if not isinstance(model_config, ModelConfig):
            raise TypeError("model_config must be ModelConfig")

        if model_slot_id is not None:
            self.agent_slot = normalize_skill_agent_slot(model_slot_id)

        self._active_model_config = model_config
        temperature = model_config.temperature
        context_window = model_config.context_window or self.config.context_window

        self.config = self.config.with_overrides(
            model=model_config.model,
            base_url=model_config.base_url,
            api_key=model_config.api_key,
            temperature=temperature,
            context_window=context_window,
        )
        self.model = self.config.model
        self.client = create_openai_client(
            base_url=model_config.base_url,
            api_key=model_config.api_key,
            metadata=model_config.metadata or None,
        )
        self.loop.client = self.client
        self.loop.model = self.model
        if hasattr(self, "compressor"):
            self.compressor.client = self.client
            self.compressor.model = self.model
        self.token_counter = TokenCounter(model=self.model)
        if hasattr(self, "context_manager"):
            resolved_window = context_window or DEFAULT_CONTEXT_WINDOW
            self.context_manager.update_context_window(resolved_window)
            self.context_manager.token_counter = self.token_counter
        self._graph = None
        self._execution_mode_last = None

    def begin_run(self, conversation_id: str) -> str:
        """Start a correlated run; returns run_id."""
        import uuid

        run_id = uuid.uuid4().hex[:12]
        self._event_context = EventContext(
            conversation_id=conversation_id,
            run_id=run_id,
        )
        self._final_response_emitted = False
        return run_id

    def end_run(self) -> None:
        """Clear run correlation context."""
        self._event_context = None
        self._final_response_emitted = False

    def set_plan_id(self, plan_id: str) -> None:
        """Attach plan_id to subsequent events in the current run."""
        if self._event_context:
            self._event_context.plan_id = plan_id

    def stamp_event(self, event: AgentEvent) -> AgentEvent:
        """Apply conversation_id / run_id / plan_id from the active run.

        One agent is shared by every dialogue of a profile, so a concurrent
        ``begin_run`` overwrites ``_event_context`` while the previous run is
        still in flight. A producer (graph node, tool loop) already names its
        own run in ``conversation_id``; the bus bridge and voice sessions route
        by that field, so overwriting it with the newest run's id moved an
        in-flight event into the other conversation's stream. Keep the
        producer's id and stamp only the ids that belong to this run.
        """
        ctx = self._event_context
        if not ctx:
            return event
        if not (event.conversation_id or "").strip() or event.conversation_id == "default":
            event.conversation_id = ctx.conversation_id
        if event.conversation_id == ctx.conversation_id:
            event.run_id = ctx.run_id
            if ctx.plan_id:
                event.plan_id = ctx.plan_id
        return event

    def emit(self, event: AgentEvent) -> None:
        """Convenience method to emit an event through the agent's bus."""
        from core.workspace import sanitize_agent_event

        # Drop a re-emit before path sanitizing can copy the event into a new
        # object that the bus would treat as unseen.
        if getattr(event, "_holix_bus_delivered", False):
            return
        self.stamp_event(event)
        self.events.emit(sanitize_agent_event(event))

    async def initialize(
        self,
        *,
        mcp_ready_timeout: float = 10.0,
        defer_skill_index: bool = False,
    ):
        """Initialize the agent (async setup)."""
        if self._initialized:
            return

        self.emit(ThinkingEvent(message="Initializing Holix Agent..."))

        await self.memory.initialize_db()

        from core.decision.runtime import bind_optional_tools

        with bind_optional_tools(self.config):
            self.tools.register_all()
        self.tools._host_agent = self
        for tool_name in ("workspace_holix", "skill_manage"):
            bound = self.tools.tools.get(tool_name)
            if bound is not None and hasattr(bound, "bind_agent"):
                bound.bind_agent(self)
        from core.extensions.agent_registry import register_agent_extensions
        from core.tools.agent_extensions import register_agent_extension_manager_tool

        # Manager tool is always available (even when extensions are kill-switched)
        register_agent_extension_manager_tool(self)
        register_agent_extensions(self)
        from core.config_utils import is_subagents_enabled
        from core.tools.subagents import register_custom_agent_tool

        # The Agents tab is a profile registry, not a Holix profile. Keep the
        # save tool even when background sub-agents are turned off.
        register_custom_agent_tool(self.tools, self)
        from core.tools.bots import register_bot_tools

        register_bot_tools(self.tools, self)
        if is_subagents_enabled(self.config):
            from core.tools.subagents import register_subagent_tools

            register_subagent_tools(self.tools, self)
        else:
            # SDD dispatch still available (mode=self); spawn needs subagents enabled
            from core.tools.sdd import register_sdd_dispatch_tool

            register_sdd_dispatch_tool(self.tools, self)
        try:
            from core.tools.a2a import register_a2a_tools

            register_a2a_tools(self.tools, self)
        except Exception:
            pass
        # Register MCP tools (if configured in profile/runtime). Non-fatal.
        # Fill popular-catalog defs for assigned-but-not-installed servers
        # (e.g. context7 on python-coder) so process-mode children inherit them.
        mcp_count = 0
        if getattr(self.config, "mcp_enabled", True):
            try:
                from core.mcp.assign import fill_assigned_mcp_servers

                assignments = getattr(self.config, "mcp_assignments", None)
                servers = fill_assigned_mcp_servers(
                    getattr(self.config, "mcp_servers", None),
                    assignments,
                )
                if servers != (getattr(self.config, "mcp_servers", None) or {}):
                    try:
                        self.config = self.config.with_overrides(mcp_servers=servers)
                    except Exception:
                        try:
                            self.config.mcp_servers = servers  # type: ignore[misc]
                        except Exception:
                            pass
                if servers:
                    mcp_count = await self.tools.register_mcp(
                        servers,
                        assignments,
                        slot="main",
                        ready_timeout=mcp_ready_timeout,
                    )
            except Exception as e:
                self.emit(ThinkingEvent(message=f"MCP init warning: {e}"))
        self.emit(
            ThinkingEvent(
                message=f"Registered {len(self.tools.tools)} tools: {', '.join(self.tools.get_tool_names())}"
                + (f" (+{mcp_count} MCP)" if mcp_count else "")
            )
        )

        self.skills.load_all_skills(defer_index=defer_skill_index)
        self.emit(ThinkingEvent(message=f"Loaded {len(self.skills.all_skills)} skills"))

        if hasattr(self.memory, "set_skills_manager"):
            self.memory.set_skills_manager(self.skills)

        enabled = []
        try:
            enabled = self.search._config.enabled_providers()
        except Exception:
            pass
        if enabled:
            self.emit(ThinkingEvent(message=f"Search providers: {', '.join(enabled)}"))

        from core.security.confirmation import RiskLevel, build_action_guard

        auto_allow_threshold = RiskLevel(self.config.auto_allow_threshold)
        interactive = not self.config.non_interactive
        self._action_guard = build_action_guard(
            event_bus=self.events,
            auto_allow_threshold=auto_allow_threshold,
            interactive=interactive,
            confirmation_timeout=self.config.confirmation_timeout,
            data_dir=self.config.data_dir,
            profile_name=self.config.profile_name,
        )
        self.tools.set_action_guard(self._action_guard)

        from core.plan_review.review_guard import build_plan_review_guard

        self._plan_review_guard = build_plan_review_guard(
            event_bus=self.events,
            interactive=interactive,
            review_timeout=self.config.plan_review_timeout,
        )

        from core.runtime.agent_sessions import register_agent_session
        from core.runtime.background_process import bind_background_process_registry

        register_agent_session(self)
        bind_background_process_registry(self.background_processes, self.config.profile_name)

        self._initialized = True
        self.emit(ThinkingEvent(message="Holix Agent ready!"))

    async def finish_deferred_init(self, *, mcp_timeout: float = 30.0) -> dict[str, int]:
        """Background completion: remaining MCP tools and deferred skill vector index."""
        if not self._initialized:
            return {"mcp_tools": 0, "skills_indexed": 0}

        mcp_tools = 0
        try:
            mcp_tools = await self.tools.finish_mcp_registration(timeout=mcp_timeout)
        except Exception:
            pass

        skills_indexed = 0
        try:
            skills_indexed = self.skills.index_all_skills()
        except Exception:
            pass

        return {"mcp_tools": mcp_tools, "skills_indexed": skills_indexed}

    def reload_agent_extensions(self) -> dict[str, Any]:
        """Hot-reload profile drop-in agent extensions (tools, slash, middleware).

        Used after the agent scaffolds a new extension so tools are available
        in the current session without restart. Local single-operator only.
        """
        from core.extensions.agent_registry import reload_agent_extensions

        result = reload_agent_extensions(self)
        loaded = result.get("loaded") or []
        self.emit(
            ThinkingEvent(
                message=(f"Agent extensions reloaded: {', '.join(loaded) if loaded else '(none)'}")
            )
        )
        return result

    async def close(self) -> None:
        """Cleanup (MCP sessions, DI container). Safe to call multiple times."""
        from core.runtime.agent_sessions import unregister_agent_session
        from core.runtime.background_process import unbind_background_process_registry

        unregister_agent_session(self)
        unbind_background_process_registry(self.config.profile_name)
        try:
            if hasattr(self.tools, "_mcp_manager") and getattr(self.tools, "_mcp_manager", None):
                await self.tools._mcp_manager.disconnect_all()
        except Exception:
            pass
        container = self._di_container
        self._di_container = None
        if container is not None:
            try:
                await container.close()
            except Exception:
                pass

    async def reload_mcp(
        self,
        mcp_servers: dict[str, Any] | None = None,
        mcp_assignments: dict[str, list[str]] | None = None,
    ) -> int:
        """Hot-reload MCP servers and their tools without full agent restart.

        - Disconnects previous MCP manager
        - Removes all previously registered mcp_* tools
        - Re-registers using provided (or current config) servers/assignments
        - Returns number of MCP tools now registered.
        - Emits ThinkingEvent so UIs can show update.
        """
        if mcp_servers is None:
            mcp_servers = getattr(self.config, "mcp_servers", {}) or {}
        if mcp_assignments is None:
            mcp_assignments = getattr(self.config, "mcp_assignments", {}) or {}
        try:
            from core.mcp.assign import fill_assigned_mcp_servers

            mcp_servers = fill_assigned_mcp_servers(mcp_servers, mcp_assignments)
        except Exception:
            mcp_servers = dict(mcp_servers or {})

        # Cleanup old MCP
        try:
            if hasattr(self.tools, "_mcp_manager") and getattr(self.tools, "_mcp_manager", None):
                await self.tools._mcp_manager.disconnect_all()
                self.tools._mcp_manager = None  # type: ignore
        except Exception:
            pass

        # Remove old MCP tools from registry (keep other tools)
        to_remove = [n for n in list(self.tools.tools.keys()) if str(n).startswith("mcp_")]
        for n in to_remove:
            self.tools.tools.pop(n, None)

        # Re-register fresh
        count = 0
        if mcp_servers:
            try:
                count = await self.tools.register_mcp(mcp_servers, mcp_assignments, slot="main")
                self.emit(ThinkingEvent(message=f"Hot-reloaded {count} MCP tools"))
            except Exception as e:
                self.emit(ThinkingEvent(message=f"MCP hot-reload warning: {e}"))
        else:
            self.emit(ThinkingEvent(message="MCP tools cleared (no servers configured)"))

        # Keep agent's config in sync for future
        try:
            self.config = self.config.with_overrides(
                mcp_servers=mcp_servers,
                mcp_assignments=mcp_assignments or {},
            )
        except Exception:
            pass

        return count

    async def run(
        self,
        user_input: str,
        conversation_id: str = "default",
        execution_mode: str | None = None,
    ) -> str:
        """Run the agent with user input."""
        if not self._initialized:
            await self.initialize()

        if execution_mode is None:
            execution_mode = self.config.execution_mode

        if self._execution_mode_last != execution_mode:
            self._graph = None
            self._execution_mode_last = execution_mode

        cycle = getattr(self, "cycle", None)
        if cycle is not None:
            await cycle.emit_turn(
                "start",
                user_input=user_input,
                conversation_id=conversation_id,
            )
        result = ""
        try:
            if self._use_langgraph:
                result = await self._run_with_graph(user_input, conversation_id, execution_mode)
            else:
                result = await self.loop.run_conversation(user_input, conversation_id)
            return result
        finally:
            if cycle is not None:
                await cycle.emit_turn(
                    "end",
                    user_input=user_input,
                    conversation_id=conversation_id,
                    result=result,
                )

    async def _run_with_graph(
        self,
        user_input: str,
        conversation_id: str = "default",
        execution_mode: str = "react",
    ) -> str:
        """Run the agent using the LangGraph execution graph."""
        from core.agent_events import ErrorEvent, FinalResponseEvent, ThinkingEvent
        from core.llm.side_model import maybe_store_session_title
        from core.runtime.executor import run_holix
        from core.runtime.file_snapshots import mark_turn_open
        from core.runtime.session_goal import continuation_message, pause_goal, take_limit_notice
        from core.tools.execution_context import is_run_cancelled

        mark_turn_open(getattr(self.config, "profile_name", None), conversation_id)
        final_response = ""
        bus_final = ""
        pending = user_input
        profile = str(getattr(self.config, "profile_name", None) or "default")

        def _capture_bus_final(event: AgentEvent) -> None:
            nonlocal bus_final
            if isinstance(event, FinalResponseEvent) and (event.content or "").strip():
                bus_final = event.content

        self.events.subscribe(_capture_bus_final)
        try:
            while True:
                final_response = ""
                bus_final = ""
                async for event in run_holix(
                    self,
                    pending,
                    conversation_id,
                    stream=False,
                    execution_mode=execution_mode,
                ):
                    self.emit(event)
                    if isinstance(event, FinalResponseEvent):
                        final_response = event.content
                    elif isinstance(event, ErrorEvent):
                        final_response = event.error
                if is_run_cancelled():
                    pause_goal(profile, conversation_id, "stopped")
                    break
                nxt = continuation_message(profile, conversation_id)
                if not nxt:
                    break
                pending = nxt
        finally:
            self.events.unsubscribe(_capture_bus_final)

        notice = take_limit_notice(profile, conversation_id)
        if notice:
            final_response = (final_response.rstrip() + "\n\n" + notice).strip()

        if not (final_response or "").strip() and (bus_final or "").strip():
            final_response = bus_final

        try:
            title = await maybe_store_session_title(
                self.client,
                self.model,
                profile=profile,
                conversation_id=conversation_id,
                user_text=user_input,
            )
            if title:
                self.emit(ThinkingEvent(message=f"session title: {title}"))
        except Exception:
            pass

        from core.workspace import sanitize_paths_in_text

        return sanitize_paths_in_text(
            final_response or "Agent completed without producing a final response."
        )

    async def get_conversation_history(
        self,
        conversation_id: str = "default",
        limit: int | None = 30,
    ) -> list:
        return await self.memory.get_conversation(conversation_id, limit)

    async def search_memory(
        self,
        query: str,
        top_k: int = 5,
        *,
        conversation_id: str | None = None,
    ) -> list:
        return await self.memory.search(query, top_k, conversation_id=conversation_id)

    def format_memory_results(
        self,
        results: list,
        *,
        conversation_id: str | None = None,
        include_current: bool = True,
        content_limit: int = 300,
    ) -> str:
        from core.memory.session_search import format_memory_search_results

        return format_memory_search_results(
            results,
            current_conversation_id=conversation_id,
            include_current=include_current,
            content_limit=content_limit,
        )

    def get_skills(self) -> dict:
        return self.skills.all_skills

    def get_tools(self) -> list:
        return self.tools.get_tool_names()

    async def list_conversations(self, limit: int = 10) -> list[dict]:
        return await self.memory.list_recent_conversations(limit)
