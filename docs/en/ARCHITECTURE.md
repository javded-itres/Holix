# Architecture

Holix is a Python agent platform with a single execution path for reasoning, event-driven observability, and pluggable tools/skills/MCP.

## Execution flow

```
HolixAgent (core/agent.py)
    → LangGraph mode graph (core/graph/)  [preferred when use_langgraph=true]
    → or legacy loop (core/agent_execution.py)
    → yields AgentEvent (core/agent_events.py)
    → ToolRegistry, MemoryManager, SkillManager, SubAgentManager
```

### LangGraph modes (cyclic orchestration)

| Mode | Graph sketch |
|------|----------------|
| `react` | `memory → meta → react ⇄ tools → reflect ⇄ react → finalize` |
| `hybrid` | `memory → meta → plan → review → react ⇄ tools → reflect → finalize` |
| `plan_and_execute` | plan/review + `step_orchestrate` + optional `delegate → collect → supervisor → rework/react` + `reflect` |

- **Meta-agent** — short pre-thinking hint (`core/graph/nodes/meta_agent_node.py`).
- **Reflexion** — post-draft quality critique + verbal retry (`reflect_node.py`).
- **Step budget** — at `max_steps`, health-check and optional extension (`core/runtime/step_budget.py`).
- **Subagents** — async/process workers; **runtime supervisor** (mid-job guidance) + **graph supervisor** (wave rework).

Product docs: [EXECUTION_MODES.md](EXECUTION_MODES.md), [SUBAGENTS.md](SUBAGENTS.md).

| Adapter | Role |
|---------|------|
| `AgentLoop` | Collects events into final string (CLI chat) |
| `StreamingAgentLoop` | SSE for API gateway |
| TUI host | Subscribes to events, slash commands, confirmations |

## Component map

| Component | Path | Role |
|-----------|------|------|
| Agent | `core/agent.py` | Orchestrates memory, skills, tools, loop |
| Graph | `core/graph/` | LangGraph modes, nodes, routers, state |
| Execution | `core/agent_execution.py` | Legacy / non-graph agent loop |
| Events | `core/agent_events.py` | Pub/sub `AgentEventBus` |
| Subagents | `core/subagents/` | Manager, spawn, supervisor, process/async runners |
| Meta / refine | `core/meta_agent.py`, `core/self_refinement/` | Advisory + quality evaluate |
| Tools | `core/tools/` | `BaseTool`, registry, browser, terminal |
| Memory | `core/memory/` | SQLite + ChromaDB |
| Skills | `core/skills/` | Markdown skills, generator, hub |
| Models | `core/models/` | Multi-provider routing |
| MCP | `core/mcp/` | MCP client and tool prefixing |
| Hub | `core/hub/` | Catalog install, slash registry |
| Security | `core/security/` | Auth, permissions, confirmations |
| DI | `core/di/` | Dishka, `HolixRuntimeConfig` |
| API | `api/gateway.py` | FastAPI, OpenAI-compatible `/v1/chat/completions` |
| CLI | `cli/main.py` | Typer entry |
| Gateway supervisor | `cli/services/supervisor.py` | Background `gateway start` |
| Doctor | `cli/doctor/` | Diagnostics |
| TUI | `cli/tui/code/` | Textual UI |
| Shared slash | `cli/shared/commands/` | TUI, Telegram, MAX, and channel packages |
| Chat channels | `core/channels/`, `cli/channels/` | HTTP, SSE, WebSocket, gRPC packages. Core does not import the host |

## Configuration

1. **`.env`** — global `Settings` (`config.py`)
2. **Profile** — `~/.holix/profiles/<name>/config.yaml`
3. **CLI flags** — per-command overrides

The workspace directory may supplement `<workspace>/.holix/skills`, `.holix/plans`, and `.holix/config.yaml` MCP. Same skill and server names override the profile. Model, providers, and auth stay on the profile.

### Profile identity

Per profile, markdown files at `profiles/<name>/`:

- `SOUL.md` — agent personality; injected as a pinned system message on every session (`core/profile/soul.py`, `prepare_session`)
- `USER.md` — user facts; merged into the system prompt when present
- `INIT.md` — onboarding gate; removed by tool `complete_agent_initialization`

Tools: `save_agent_soul`, `save_user_profile` in `core/tools/profile_identity.py`.

## Extension points

- **Events** — subscribe to `AgentEventBus` for UI, logging, metrics without changing the loop
- **Tools** — subclass `BaseTool` from `core.framework` (the same class as `core.tools.base.BaseTool`) and register it with `register_tools` on an agent extension. Do not edit `core/tools/registry.py`. See [FRAMEWORK.md](FRAMEWORK.md).
- **Skills** — markdown under `data/skills/`; hub bundles under `data/skills/_hub/`
- **MCP** — `mcp_<server>_<tool>` naming in profile config

## Interfaces

| Interface | Entry |
|-----------|--------|
| TUI | `holix tui` |
| Chat REPL | `holix chat-command` |
| One-shot | `holix run` |
| HTTP | `holix gateway start` → FastAPI |
| Telegram | `holix telegram run` or gateway companion |
| MAX | gateway companion |
| Chat channel | package entry point `holix.channels`; routes on the gateway |

## Target layering (refactor in progress)

Dependency direction:

```
cli / api / integrations  →  core
```

| Layer | Location | Role |
|-------|----------|------|
| Presentation | `cli/`, `api/`, `integrations/` | UX, HTTP, messengers |
| Application | `core/application/`, `core/di/` | run scope, profile runtime, Dishka |
| Domain (thin) | `core/domain/` | `RunContext`, `GraphRuntime` |
| Infrastructure in core | `core/memory/`, `core/tools/`, … | storage, tools, graph |

**Rules:**

1. `core` must not import `cli`, `api`, or `integrations` (enforced by `tests/test_architecture_boundaries.py`).
2. Profile management lives in `core.profile` (`cli.core` re-exports for compatibility).
3. SSE formatting lives in `core.presenters.sse` (API re-exports).
4. Agent construction goes through Dishka (`core.di.create_agent`).
5. Gateway process services (registry, stores, auth, locks) live in Dishka APP
   scope (`create_async_container(..., gateway=True)`). Routers inject via
   `FromDishka[...]`. Lifespan calls `api.state.bind_from_container(container)`
   so non-request code and tests can use the same instances through `api.state`.

Outer behavior (Telegram/MAX companions, cron notify, profile-delete messages,
and channel companions) is registered via ``core.plugins`` hooks from
``integrations.bootstrap`` — core never imports `cli` / `api` / `integrations`
(enforced by tests). The channel contract stays in `core.channels`. The host
that runs slash commands stays in `cli.channels`.

## See also

- [EXECUTION_MODES.md](EXECUTION_MODES.md) — modes, Reflexion, step budget
- [SUBAGENTS.md](SUBAGENTS.md) — workers and supervisor
- [CLI.md](CLI.md)
- [GATEWAY.md](GATEWAY.md) · [CHANNELS.md](CHANNELS.md)
- [SECURITY.md](SECURITY.md)
