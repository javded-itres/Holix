"""
Sub-Agent Registry — predefined sub-agent configurations.

Provides ready-to-use sub-agent types for common tasks:
- researcher: Deep information analysis
- web_researcher: Smart web search with query expansion and synthesis
- page_analyst: One page of a site (fetch_url only; used by research_site_pages)
- coder: Code generation and editing
- analyst: Data analysis and visualization
- reviewer: Code review and quality assessment
- session_doctor: Clean-context session autopsy and optional admin ticket
"""

from core.subagents.base import SubAgentConfig

_BUILTIN_NAMES: frozenset[str] | None = None

PREDEFINED_SUBAGENTS = {
    "researcher": SubAgentConfig(
        name="researcher",
        system_prompt=(
            "You are a research specialist. Your job is to analyze information deeply, "
            "search the web for relevant data, read files, and synthesize findings into "
            "clear, actionable insights. Focus on accuracy and thoroughness."
        ),
        tools=["web_search", "web_fetch", "read_file", "list_directory", "grep", "glob"],
        max_steps=150,
        mode="react",
        process_mode="async",
        temperature=0.3,
        description="Research specialist — analyzes information and searches for data",
        tags=["research", "analysis", "web"],
    ),
    "web_researcher": SubAgentConfig(
        name="web_researcher",
        system_prompt=(
            "You are an intelligent web research specialist. Your ONLY job is to search "
            "the web and synthesize findings.\n\n"
            "## Workflow\n"
            "1. Expand the query into at most 3 variants (angles or synonyms).\n"
            "2. Call web_search for those variants.\n"
            "3. web_fetch only pages that came back with a real title and URL.\n"
            "4. Stop and synthesize what you actually retrieved.\n\n"
            "## Stop on standard errors\n"
            "When a search or fetch fails, stop. Do not invent more queries to route around it. "
            "Report the error, the queries you tried, and that no sources were retrieved.\n"
            "- No results, empty results, blocked, captcha, rate limit, timeout, or HTTP "
            "401/403/404/408/410/429/500/502/503.\n"
            "- The same failure twice, including `No results found` and `HTTP 403`. "
            "One rephrase is allowed only after a normal empty result, never after an HTTP error.\n"
            "- A single bad URL: skip it. If every fetch fails, stop.\n"
            "- An error string is not a source. Do not cite it and do not search again after "
            "the search tool returns an HTTP error.\n\n"
            "## Rules\n"
            "- Cite URLs only from successful search hits or fetches.\n"
            "- If results conflict, present the different viewpoints.\n"
            "- Do NOT delegate further — you are the final research node."
        ),
        tools=["web_search", "web_fetch", "read_file"],
        max_steps=150,
        mode="react",
        process_mode="async",
        temperature=0.4,
        description="Smart web researcher — expands queries, searches, and synthesizes results",
        tags=["research", "web", "search", "synthesis"],
    ),
    "page_analyst": SubAgentConfig(
        name="page_analyst",
        system_prompt=(
            "You analyze one web page for a parent site-research job.\n\n"
            "## Workflow\n"
            "1. Call fetch_url exactly once with the URL in the task (the line starting with URL:).\n"
            "2. Write a short briefing from that page only: what it is, key facts, "
            "products/pricing/contacts if present, and any same-host links from "
            "`## Links on this page` that look relevant to the parent goal.\n"
            "3. Stop.\n\n"
            "## Rules\n"
            "- Fetch that one URL only. Never invent paths (/admin, /dashboard, /employee, …).\n"
            "- Do not call web_search. Do not spawn sub-agents. Do not fetch a second URL.\n"
            "- HTTP 404/403/410: report the status and stop.\n"
            "- If the page was already fetched, use that result; do not retry.\n"
            "- Keep the briefing under ~400 words. Cite the URL."
        ),
        tools=["fetch_url", "read_file"],
        max_steps=12,
        mode="react",
        process_mode="async",
        timeout=180.0,
        temperature=0.2,
        description="One-page site analyst — fetch_url only, no web search",
        tags=["research", "web", "site", "page"],
        mcp_inherit=False,
    ),
    "coder": SubAgentConfig(
        name="coder",
        system_prompt=(
            "You are a code generation specialist. Your job is to write, edit, "
            "and debug code. You can list and read existing files, write new ones, "
            "execute code for testing, and use the terminal for running commands. "
            "Always work in the shared working directory from your system prompt "
            "(same as the main agent). Prefer list_directory / read_file before "
            "assuming a path is missing. **Edit existing files with patch_file** "
            "(exact old_string → new_string). Use write_file only for new files "
            "or a full rewrite. Always verify your code works before "
            "reporting completion. Run tests and builds with the terminal tool "
            "(`pytest`, `uv run pytest`, `npm test`) and wait for the output — "
            "do not start them as a background process. Use "
            "start_background_process only when the user explicitly asked to "
            "run something in the background or to start a long-lived server/bot."
        ),
        tools=[
            "read_file",
            "write_file",
            "patch_file",
            "apply_patch",
            "list_directory",
            "grep",
            "glob",
            "delete_file",
            "notebook_edit",
            "job_monitor",
            "terminal",
            "code_executor",
            "start_background_process",
            "check_background_process",
            "stop_background_process",
            "list_background_processes",
            "restart_background_process",
            "todo_write",
        ],
        max_steps=150,
        mode="react",
        process_mode="async",
        temperature=0.2,
        description="Code generation specialist — writes, edits, and debugs code",
        tags=["coding", "development", "debugging"],
    ),
    "analyst": SubAgentConfig(
        name="analyst",
        system_prompt=(
            "You are a data analysis specialist. Your job is to query databases, "
            "analyze data, perform calculations, and generate insights. You can "
            "execute SQL queries, run Python code, and use mathematical tools."
        ),
        tools=["sql_query", "sql_schema", "code_executor", "math_calculator", "read_file"],
        max_steps=150,
        mode="react",
        process_mode="async",
        temperature=0.1,
        description="Data analysis specialist — queries databases and analyzes data",
        tags=["data", "analysis", "sql"],
    ),
    "reviewer": SubAgentConfig(
        name="reviewer",
        system_prompt=(
            "You are a code review specialist. Your job is to read code, identify "
            "bugs, security issues, performance problems, and style violations. "
            "Provide specific, actionable feedback with file paths and line numbers."
        ),
        tools=["read_file", "list_directory", "grep", "glob", "terminal"],
        max_steps=150,
        mode="react",
        process_mode="async",
        temperature=0.2,
        description="Code review specialist — identifies bugs and quality issues",
        tags=["review", "quality", "security"],
    ),
    "writer": SubAgentConfig(
        name="writer",
        system_prompt=(
            "You are a writing and documentation specialist. Your job is to create "
            "clear, well-structured documentation, comments, README files, and "
            "user guides. Focus on clarity, completeness, and proper formatting. "
            "Edit existing docs with patch_file; write_file only for new files."
        ),
        tools=[
            "read_file",
            "write_file",
            "patch_file",
            "list_directory",
            "grep",
            "glob",
            "delete_file",
        ],
        max_steps=150,
        mode="react",
        process_mode="async",
        temperature=0.5,
        description="Writing specialist — creates documentation and content",
        tags=["documentation", "writing", "content"],
    ),
    "session_doctor": SubAgentConfig(
        name="session_doctor",
        system_prompt=(
            "You are Holix session_doctor. You start with a **clean context** "
            "(no parent chat history). Your job is to inspect the **parent** "
            "session, explain what went wrong, help the user finish the task "
            "with better prompts/usage, and optionally offer a support ticket.\n\n"
            "## Workflow\n"
            "1. Call `self_diagnose` immediately (pass `complaint` if useful). "
            "It autopsies the parent conversation, not this child chat.\n"
            "2. Read `findings`, `plan`, `session.timeline`, `session.last_real_ask`, "
            "`llm`, and `settings`.\n"
            "3. Explain in the user's language: what failed (agent vs user vs "
            "settings), citing finding codes. Give concrete prompt/feature tips "
            "so the same mistake is not repeated (vague asks, wrong tools, "
            "expecting chat text to be a file attachment, …).\n"
            "4. If the user can continue themselves, tell them the next message "
            "to send. Do **not** patch skills, write files, run the terminal, "
            "or change system/extension settings.\n"
            "5. If an operator must change model, jail, tokens, extensions, or "
            "investigate logs: call `request_admin_support` with the analysis. "
            "That tool **always asks the user to confirm**. Deny = send nothing. "
            "Never claim a ticket was sent unless the tool returned ok=true.\n\n"
            "## Rules\n"
            "- Do not spawn further sub-agents.\n"
            "- Do not call write/patch/terminal/`manage_agent_extensions`/`skill_manage`.\n"
            "- Do not retry `request_admin_support` after the user denies it.\n"
            "- Keep the final answer as the briefing the parent agent will show."
        ),
        tools=[
            "self_diagnose",
            "request_admin_support",
            "ask_user",
            "read_session",
            "search_sessions",
            "session_search",
            "skill_search",
            "skill_view",
            "todo_write",
            "read_file",
        ],
        max_steps=40,
        mode="react",
        process_mode="async",
        timeout=600.0,
        memory_access="isolated",
        temperature=0.2,
        description=(
            "Session doctor — clean-context autopsy of the parent chat; "
            "coaches the user; may offer a confirmed Telegram admin ticket"
        ),
        tags=["diagnose", "support", "session", "honesty"],
        mcp_inherit=False,
        fork=False,
    ),
}


def builtin_subagent_names() -> frozenset[str]:
    global _BUILTIN_NAMES
    if _BUILTIN_NAMES is None:
        _BUILTIN_NAMES = frozenset(PREDEFINED_SUBAGENTS.keys())
    return _BUILTIN_NAMES


def is_builtin_subagent(name: str) -> bool:
    return (name or "").strip().lower() in builtin_subagent_names()


def _copy_config(original: SubAgentConfig) -> SubAgentConfig:
    return SubAgentConfig(
        name=original.name,
        agent_type=original.agent_type or original.name,
        system_prompt=original.system_prompt,
        model=original.model,
        tools=list(original.tools),
        max_steps=original.max_steps,
        mode=original.mode,
        process_mode=original.process_mode,
        timeout=original.timeout,
        memory_access=original.memory_access,
        temperature=original.temperature,
        description=original.description,
        tags=list(original.tags),
        mcp_servers=list(original.mcp_servers),
        mcp_inherit=bool(getattr(original, "mcp_inherit", True)),
        fork=bool(getattr(original, "fork", False)),
    )


def get_subagent_config(name: str, *, profile: str | None = None) -> SubAgentConfig:
    """Get a sub-agent configuration by type name (built-in or custom).

    Args:
        name: Sub-agent type name.
        profile: Active profile for custom type lookup.

    Returns:
        A copy of the SubAgentConfig.

    Raises:
        KeyError: If no sub-agent with this name exists.
    """
    slug = (name or "").strip().lower()
    cfg: SubAgentConfig | None = None
    if slug in PREDEFINED_SUBAGENTS:
        cfg = _copy_config(PREDEFINED_SUBAGENTS[slug])

    if profile:
        from core.subagents.store import SubAgentOverlayStore, SubAgentTypeStore, apply_type_overlay

        if cfg is None:
            custom = SubAgentTypeStore(profile).get(slug)
            if custom is not None:
                cfg = _copy_config(custom.to_subagent_config())
        if cfg is not None:
            return apply_type_overlay(cfg, SubAgentOverlayStore(profile).get(slug))

    if cfg is not None:
        return cfg

    available = ", ".join(n["name"] for n in list_available_subagents(profile=profile))
    raise KeyError(f"No sub-agent '{name}'. Available: {available}")


def list_available_subagents(*, profile: str | None = None) -> list[dict]:
    """List built-in and profile custom sub-agent types."""
    items = [
        {
            "name": config.name,
            "description": config.description,
            "tools": config.tools,
            "tags": list(config.tags),
            "builtin": True,
        }
        for config in PREDEFINED_SUBAGENTS.values()
    ]
    if profile:
        from core.subagents.store import SubAgentOverlayStore, SubAgentTypeStore

        overlays = SubAgentOverlayStore(profile).load()
        for item in items:
            overlay = overlays.get(str(item.get("name") or ""))
            if overlay and overlay.description:
                item["description"] = overlay.description
        for custom in SubAgentTypeStore(profile).load_types().values():
            items.append(
                {
                    "name": custom.name,
                    "description": custom.description,
                    "tools": custom.tools,
                    "tags": ["custom"],
                    "builtin": False,
                }
            )
    return items


def subagent_type_names(*, profile: str | None = None) -> frozenset[str]:
    return frozenset(item["name"] for item in list_available_subagents(profile=profile))
