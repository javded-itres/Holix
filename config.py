from core.env_loader import bootstrap_env
from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

bootstrap_env()


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    # Environment
    holix_env: str = Field(default="development", description="development | production")
    encryption_mode: str = Field(
        default="linux-production",
        validation_alias=AliasChoices(
            "HOLIX_ENCRYPTION_MODE",
            "HOLIX_ENCRYPTION_POLICY",
        ),
        description="off | linux-production | on",
    )

    # LLM Configuration
    model: str = "qwen2.5-coder:32b"
    base_url: str = "http://localhost:11434/v1"
    api_key: str = "ollama"
    temperature: float = 0.7

    # Agent Configuration
    max_steps: int = 90
    max_steps_extend_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "HOLIX_MAX_STEPS_EXTEND_ENABLED",
            "MAX_STEPS_EXTEND_ENABLED",
        ),
        description=(
            "When max_steps is hit, check if agent is still making relevant progress "
            "and grant extra steps instead of stopping immediately"
        ),
    )
    max_steps_extend_by: int = Field(
        default=30,
        validation_alias=AliasChoices("HOLIX_MAX_STEPS_EXTEND_BY", "MAX_STEPS_EXTEND_BY"),
        description="How many steps to add when progress check passes",
    )
    max_steps_max_extensions: int = Field(
        default=10,
        validation_alias=AliasChoices(
            "HOLIX_MAX_STEPS_MAX_EXTENSIONS",
            "MAX_STEPS_MAX_EXTENSIONS",
        ),
        description="Max number of automatic step-budget extensions per run",
    )
    max_steps_user_max_extensions: int = Field(
        default=10,
        validation_alias=AliasChoices(
            "HOLIX_MAX_STEPS_USER_MAX_EXTENSIONS",
            "MAX_STEPS_USER_MAX_EXTENSIONS",
        ),
        description="Max Continue clicks after auto-extend stops (each grants extend_by steps)",
    )
    max_steps_hard_cap: int = Field(
        default=0,
        validation_alias=AliasChoices("HOLIX_MAX_STEPS_HARD_CAP", "MAX_STEPS_HARD_CAP"),
        description="Absolute max_steps after extensions (0 = base + extend_by * max_extensions)",
    )
    subagent_max_steps_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "HOLIX_SUBAGENT_MAX_STEPS_ENABLED",
            "SUBAGENT_MAX_STEPS_ENABLED",
        ),
        description="When False, spawned sub-agents run with max_steps=0 (unlimited)",
    )
    subagent_max_steps: int = Field(
        default=0,
        validation_alias=AliasChoices("HOLIX_SUBAGENT_MAX_STEPS", "SUBAGENT_MAX_STEPS"),
        description="Override type default max_steps for sub-agents when > 0 and limits are on",
    )
    agent_max_tokens: int = Field(
        default=8192,
        validation_alias=AliasChoices("HOLIX_AGENT_MAX_TOKENS", "AGENT_MAX_TOKENS"),
        description="Default max_tokens for plan/coding agent steps (reasoning models need headroom)",
    )
    agent_chat_max_tokens: int = Field(
        default=8192,
        validation_alias=AliasChoices(
            "HOLIX_AGENT_CHAT_MAX_TOKENS",
            "AGENT_CHAT_MAX_TOKENS",
        ),
        description=(
            "Default max_tokens for free-chat / messenger ReAct steps "
            "(aligned with agent_max_tokens; monologue blocked by honesty/tool_choice)"
        ),
    )
    llm_step_timeout: float = 600.0
    data_dir: str = "data"
    context_window: int = 131072

    # LangGraph Configuration
    use_langgraph: bool = True
    execution_mode: str = "react"
    langgraph_checkpoint_db_path: str = "data/memory/checkpoints.db"
    # Auto-reset checkpoints.db (+ WAL/SHM) when over size limit (per profile).
    # Does not touch memory.db / ltm.db. 0 MiB disables size-based prune.
    checkpoint_auto_prune: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "HOLIX_CHECKPOINT_AUTO_PRUNE",
            "CHECKPOINT_AUTO_PRUNE",
        ),
        description="Reset LangGraph checkpoints.db when over checkpoint_max_mb",
    )
    checkpoint_max_mb: int = Field(
        default=200,
        validation_alias=AliasChoices(
            "HOLIX_CHECKPOINT_MAX_MB",
            "CHECKPOINT_MAX_MB",
        ),
        description=(
            "Max size of checkpoints.db including WAL/SHM in MiB before auto-reset "
            "(delete and recreate empty). 0 disables. Default 200."
        ),
    )

    # Sub-Agent Configuration
    enable_subagents: bool = True
    subagent_default_process_mode: str = "async"
    subagent_max_concurrent: int = 4
    subagent_process_timeout: float = 3600.0
    subagent_heartbeat_interval: float = 5.0
    # Runtime supervisor: watch stuck jobs and inject guidance (same job)
    subagent_supervisor_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "HOLIX_SUBAGENT_SUPERVISOR_ENABLED",
            "SUBAGENT_SUPERVISOR_ENABLED",
        ),
        description="Background supervisor watches sub-agents and injects guidance on loop/hang",
    )
    subagent_supervisor_poll_s: float = Field(
        default=4.0,
        validation_alias=AliasChoices("HOLIX_SUBAGENT_SUPERVISOR_POLL_S"),
        description="Supervisor poll interval seconds",
    )
    subagent_supervisor_idle_s: float = Field(
        default=300.0,
        validation_alias=AliasChoices("HOLIX_SUBAGENT_SUPERVISOR_IDLE_S"),
        description="Seconds without activity before treating a job as hung",
    )
    subagent_supervisor_max_interventions: int = Field(
        default=3,
        validation_alias=AliasChoices("HOLIX_SUBAGENT_SUPERVISOR_MAX_INTERVENTIONS"),
        description="Max guidance interventions per sub-agent job",
    )
    subagent_supervisor_cooldown_s: float = Field(
        default=45.0,
        validation_alias=AliasChoices("HOLIX_SUBAGENT_SUPERVISOR_COOLDOWN_S"),
        description="Minimum seconds between interventions for the same job",
    )
    subagent_supervisor_loop_cooldown_s: float = Field(
        default=8.0,
        validation_alias=AliasChoices("HOLIX_SUBAGENT_SUPERVISOR_LOOP_COOLDOWN_S"),
        description="Minimum seconds between loop-break guidance for the same job",
    )
    git_worktrees_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices("HOLIX_GIT_WORKTREES_ENABLED"),
        description="Create a git worktree when sdd_create_change runs (off unless HOLIX_WORKTREE=1 or the profile enables it)",
    )
    git_worktrees_dirname: str = Field(
        default=".holix/worktrees",
        validation_alias=AliasChoices("HOLIX_GIT_WORKTREES_DIRNAME"),
        description="Directory under the clone root for SDD change worktrees",
    )
    git_worktrees_max: int = Field(
        default=8,
        validation_alias=AliasChoices("HOLIX_GIT_WORKTREES_MAX"),
        description="Max Holix-managed worktrees per clone",
    )
    file_snapshots_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices("HOLIX_FILE_SNAPSHOTS"),
        description="Auto snapshot the workspace before the first mutating tool of a turn",
    )
    code_index_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices("HOLIX_CODE_INDEX"),
        description="Allow semantic_search without a per-session enable",
    )
    small_model: str = Field(
        default="",
        validation_alias=AliasChoices("HOLIX_SMALL_MODEL"),
        description="Model for titles, context compression, memory summaries, commit subjects",
    )
    goal_max_continuations: int = Field(
        default=1,
        validation_alias=AliasChoices("HOLIX_GOAL_CONTINUATIONS"),
        description="Extra turns while a session goal stays active",
    )

    # Agent response pipeline: classic ≈1.0.2 (default) | modern anti-monologue
    agent_pipeline: str = Field(
        default="classic",
        validation_alias=AliasChoices("HOLIX_AGENT_PIPELINE", "AGENT_PIPELINE"),
        description=(
            "Response pipeline: 'classic' (≈1.0.2, default) or 'modern' "
            "(tools-first / monologue honesty). Messenger menu can override per profile."
        ),
    )

    # Meta-Agent Configuration (pre-thinking advisory — Reflexion setup)
    # Default off under classic pipeline; enable via menu or HOLIX_ENABLE_META_AGENT.
    enable_meta_agent: bool = Field(
        default=False,
        validation_alias=AliasChoices("HOLIX_ENABLE_META_AGENT", "ENABLE_META_AGENT"),
        description="Run meta-agent after memory retrieval for strategic hints",
    )

    # Self-Refinement / Reflexion Configuration (evaluate draft → verbal feedback → retry)
    # Default off (classic 1.0.2-quiet path). Enable via menu or HOLIX_ENABLE_SELF_REFINEMENT.
    enable_self_refinement: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "HOLIX_ENABLE_SELF_REFINEMENT",
            "ENABLE_SELF_REFINEMENT",
        ),
        description="After a draft final answer, evaluate quality and retry with reflection",
    )
    auto_session_doctor: bool = Field(
        default=True,
        validation_alias=AliasChoices("HOLIX_AUTO_SESSION_DOCTOR"),
        description=(
            "Spawn session_doctor when a turn contradicts tool results. "
            "Set false or HOLIX_AUTO_SESSION_DOCTOR=0 to leave that to «проверь себя»."
        ),
    )
    max_refinement_iterations: int = Field(
        default=2,
        validation_alias=AliasChoices("HOLIX_MAX_REFINEMENT_ITERATIONS"),
        description="Max Reflexion retries after a draft answer",
    )
    refinement_quality_threshold: float = Field(
        default=0.7,
        validation_alias=AliasChoices("HOLIX_REFINEMENT_QUALITY_THRESHOLD"),
        description="Accept draft when quality_score >= threshold",
    )

    # Evolution Configuration
    enable_evolution: bool = False
    evolution_auto_learn: bool = True

    # Confirmation / Safety Configuration
    auto_allow_threshold: str = Field(
        default="low",
        validation_alias=AliasChoices(
            "AUTO_ALLOW_THRESHOLD",
            "HOLIX_AUTO_ALLOW_THRESHOLD",
        ),
        description="Risk ceiling auto-approved without UI: no|low|medium|high",
    )
    non_interactive: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "NON_INTERACTIVE",
            "HOLIX_NON_INTERACTIVE",
        ),
        description=(
            "No confirmation UI. Tools above auto_allow_threshold are denied "
            "(not auto-approved). Prefer AUTO_ALLOW_THRESHOLD=high for unattended runs."
        ),
    )
    confirmation_timeout: int = 0  # 0 = wait indefinitely for user approval
    # Benchmarks / CI: force auto_allow=high and disable plan-review prompts.
    # Does not disable ActionGuard audit logs (auto_allowed still INFO).
    holix_unattended: bool = Field(
        default=False,
        validation_alias=AliasChoices("HOLIX_UNATTENDED", "HOLIX_BENCH"),
        description="Unattended mode for benches/CI: auto_allow high, no plan review",
    )

    # Plan Review Configuration
    plan_review_enabled: bool = True
    # 0 = wait indefinitely for user confirmation (same as confirmation_timeout).
    # Positive seconds = auto-reject after timeout (unattended / CI).
    plan_review_timeout: int = 0

    # Plan Execution Configuration
    max_steps_per_plan_step: int = 5
    plan_generation_timeout: float = 600.0
    plan_generation_retries: int = 2
    plan_generation_max_tokens: int = 12000

    # Memory Configuration
    memory_db_path: str = "data/memory/memory.db"
    vector_db_path: str = "data/memory/vector_db"
    ltm_db_path: str = "data/memory/ltm.db"
    enable_long_term_memory: bool = True
    auto_summarize_conversations: bool = True
    vector_backend: str = Field(
        default="chroma",
        validation_alias=AliasChoices(
            "HOLIX_VECTOR_BACKEND",
            "VECTOR_BACKEND",
        ),
        description="Agent vector store: chroma (default) | pgvector | memory",
    )
    vector_dsn: str = Field(
        default="",
        validation_alias=AliasChoices(
            "HOLIX_VECTOR_DSN",
            "HOLIX_VECTOR_DATABASE_URL",
            "VECTOR_DSN",
        ),
        description="Postgres DSN when vector_backend=pgvector (else STUDIO_DATABASE_URL)",
    )
    vector_dim: int = Field(
        default=384,
        validation_alias=AliasChoices("HOLIX_VECTOR_DIM", "VECTOR_DIM"),
        description="Embedding size. MiniLM ONNX default is 384.",
    )
    vector_table: str = Field(
        default="holix_vectors",
        validation_alias=AliasChoices("HOLIX_VECTOR_TABLE", "VECTOR_TABLE"),
        description="Postgres table for holix_vectors",
    )

    # Skills Configuration
    skills_dir: str = "data/skills"

    # Browser automation (Playwright)
    enable_browser_tools: bool = False
    browser_headless: bool = True
    browser_viewport_width: int = 1280
    browser_viewport_height: int = 720
    browser_allowed_hosts: str = ""

    # API Gateway
    gateway_host: str = "127.0.0.1"
    gateway_port: int = 8000
    gateway_with_docs: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "HOLIX_GATEWAY_WITH_DOCS",
            "HOLIX_GATEWAY_DOCS",
            "HELIX_GATEWAY_WITH_DOCS",
            "HELIX_GATEWAY_DOCS",
        ),
        description="Start documentation site together with holix gateway start",
    )
    docs_host: str = Field(
        default="127.0.0.1",
        validation_alias=AliasChoices("HOLIX_DOCS_HOST", "HELIX_DOCS_HOST"),
    )
    docs_port: int = Field(
        default=8080,
        validation_alias=AliasChoices("HOLIX_DOCS_PORT", "HELIX_DOCS_PORT"),
    )
    require_auth: bool = Field(
        default=True,
        validation_alias=AliasChoices("HOLIX_REQUIRE_AUTH", "REQUIRE_AUTH"),
    )
    cors_origins: str = "http://127.0.0.1:8000,http://localhost:8000"
    api_keys_db_path: str = Field(
        default="security/api_keys.db",
        validation_alias=AliasChoices("HOLIX_API_KEYS_DB", "API_KEYS_DB"),
    )
    api_key_pepper: str = Field(
        default="",
        validation_alias=AliasChoices("HOLIX_API_KEY_PEPPER", "API_KEY_PEPPER"),
    )
    rate_limit_rpm: int = 100
    admin_rate_limit_rpm: int = 30
    public_rate_limit_rpm: int = 60
    enable_prometheus_metrics: bool = True

    # Documentation-site chat widget (isolated profile, no agent tools)
    docs_chat_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "HOLIX_DOCS_CHAT_ENABLED",
            "HELIX_DOCS_CHAT_ENABLED",
        ),
    )
    docs_chat_profile: str = Field(
        default="docs",
        validation_alias=AliasChoices(
            "HOLIX_DOCS_CHAT_PROFILE",
            "HELIX_DOCS_CHAT_PROFILE",
        ),
        description="Profile with LLM credentials for the public docs assistant only",
    )
    docs_chat_token: str = Field(
        default="",
        validation_alias=AliasChoices(
            "HOLIX_DOCS_CHAT_TOKEN",
            "HELIX_DOCS_CHAT_TOKEN",
        ),
        description="Shared token for docs server proxy → gateway (not exposed to browsers)",
    )
    docs_chat_rate_limit_rpm: int = Field(
        default=30,
        validation_alias=AliasChoices(
            "HOLIX_DOCS_CHAT_RATE_LIMIT_RPM",
            "HELIX_DOCS_CHAT_RATE_LIMIT_RPM",
        ),
    )
    docs_chat_model: str = Field(
        default="",
        validation_alias=AliasChoices(
            "HOLIX_DOCS_CHAT_MODEL",
            "HELIX_DOCS_CHAT_MODEL",
        ),
        description="Optional model override for docs chat (use a non-reasoning model like smart)",
    )
    docs_chat_max_tokens: int = Field(
        default=4096,
        validation_alias=AliasChoices(
            "HOLIX_DOCS_CHAT_MAX_TOKENS",
            "HELIX_DOCS_CHAT_MAX_TOKENS",
        ),
    )

    # Tools (production hardening)
    enable_code_executor: bool = True
    enable_terminal_tool: bool = True
    terminal_command_whitelist: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "HOLIX_TERMINAL_COMMAND_WHITELIST",
            "TERMINAL_COMMAND_WHITELIST",
        ),
    )
    # Comma-separated extra base commands or prefixes (e.g. holix,uv run,docker)
    terminal_whitelist_extra: str = Field(
        default="",
        validation_alias=AliasChoices(
            "HOLIX_TERMINAL_WHITELIST_EXTRA",
            "TERMINAL_WHITELIST_EXTRA",
        ),
    )
    # Destructive shell patterns (rm -rf, dd, curl | sh, …). Applies even when
    # the allowlist is off; set false only for a fully trusted host.
    terminal_dangerous_patterns: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "HOLIX_TERMINAL_DANGEROUS_PATTERNS",
            "TERMINAL_DANGEROUS_PATTERNS",
        ),
    )

    # Telegram
    telegram_require_allowlist_in_production: bool = True
    telegram_voice_enabled: bool = Field(
        default=True,
        validation_alias="HOLIX_TELEGRAM_VOICE_ENABLED",
    )
    telegram_voice_language: str = Field(
        default="",
        validation_alias="HOLIX_TELEGRAM_VOICE_LANGUAGE",
        description="Whisper language hint (ISO-639-1), empty = auto-detect",
    )
    telegram_files_enabled: bool = Field(
        default=True,
        validation_alias="HOLIX_TELEGRAM_FILES_ENABLED",
    )
    telegram_max_file_mb: int = Field(
        default=20,
        validation_alias="HOLIX_TELEGRAM_MAX_FILE_MB",
    )
    telegram_vision_model: str = Field(
        default="",
        validation_alias="HOLIX_TELEGRAM_VISION_MODEL",
        description=(
            "Vision model for Telegram images. Empty or default = the Studio "
            "recognition setting, or the session pin when that setting is empty. "
            "search_model = look through provider catalogs for a recognizer, "
            "skipping image generators."
        ),
    )
    telegram_image_router_enabled: bool = Field(
        default=False,
        validation_alias="HOLIX_TELEGRAM_IMAGE_ROUTER_ENABLED",
        description="Helix-side image routing (off when LiteLLM vision-auto handles routing)",
    )
    telegram_media_group_delay_ms: int = Field(
        default=800,
        validation_alias="HOLIX_TELEGRAM_MEDIA_GROUP_DELAY_MS",
        description="Wait for all items in a Telegram album before processing",
    )

    # MAX messenger
    max_files_enabled: bool = Field(
        default=True,
        validation_alias="HELIX_MAX_FILES_ENABLED",
    )
    max_max_file_mb: int = Field(
        default=20,
        validation_alias="HELIX_MAX_MAX_FILE_MB",
    )

    # Whisper / voice transcription (Telegram)
    openai_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("OPENAI_API_KEY"),
    )
    openai_base_url: str = Field(
        default="https://api.openai.com/v1",
        validation_alias=AliasChoices("OPENAI_BASE_URL"),
    )
    whisper_api_key: str = Field(
        default="",
        validation_alias="HOLIX_WHISPER_API_KEY",
        description="Override API key for transcription (e.g. LiteLLM virtual key)",
    )
    whisper_base_url: str = Field(
        default="",
        validation_alias="HOLIX_WHISPER_BASE_URL",
        description="Override base URL for transcription (e.g. http://host:4000/v1)",
    )
    whisper_use_profile_litellm: bool = Field(
        default=True,
        validation_alias="HOLIX_WHISPER_USE_PROFILE_LITELLM",
        description="Fallback to profile litellm provider when no whisper/openai keys set",
    )
    whisper_backend: str = Field(
        default="api",
        validation_alias="HOLIX_WHISPER_BACKEND",
        description="api | local | auto — auto picks local when faster-whisper installed and no API keys",
    )
    whisper_local_model: str = Field(
        default="base",
        validation_alias="HOLIX_WHISPER_LOCAL_MODEL",
        description="faster-whisper size: tiny, base, small, medium, large-v3, …",
    )
    whisper_local_device: str = Field(
        default="cpu",
        validation_alias="HOLIX_WHISPER_LOCAL_DEVICE",
        description="cpu | cuda | auto",
    )
    whisper_local_compute_type: str = Field(
        default="int8",
        validation_alias="HOLIX_WHISPER_LOCAL_COMPUTE_TYPE",
        description="CTranslate2 type: int8 (cpu), float16 (gpu), …",
    )
    whisper_auto_download: bool = Field(
        default=True,
        validation_alias="HOLIX_WHISPER_AUTO_DOWNLOAD",
        description="Pre-download local faster-whisper weights on Telegram bot startup",
    )
    whisper_local_download_root: str = Field(
        default="",
        validation_alias="HOLIX_WHISPER_LOCAL_DOWNLOAD_ROOT",
        description="Directory for faster-whisper model cache (default: ~/.holix/models/whisper)",
    )
    whisper_model: str = Field(
        default="whisper-1",
        validation_alias=AliasChoices("HOLIX_WHISPER_MODEL", "WHISPER_MODEL"),
    )
    voice_audiosocket_host: str = Field(
        default="127.0.0.1",
        validation_alias="HOLIX_VOICE_AUDIOSOCKET_HOST",
        description="Asterisk AudioSocket bind address. Used when the port is set.",
    )
    voice_audiosocket_port: int = Field(
        default=0,
        validation_alias="HOLIX_VOICE_AUDIOSOCKET_PORT",
        description="Asterisk AudioSocket TCP port. 0 disables the phone listener.",
    )
    voice_tts_base_url: str = Field(
        default="",
        validation_alias="HOLIX_TTS_BASE_URL",
        description="OpenAI-compatible TTS base URL. Empty sends text only (the browser can speak).",
    )
    voice_tts_api_key: str = Field(
        default="",
        validation_alias="HOLIX_TTS_API_KEY",
        description="Bearer token for HOLIX_TTS_BASE_URL.",
    )
    voice_tts_model: str = Field(
        default="tts-1",
        validation_alias="HOLIX_TTS_MODEL",
    )
    voice_tts_voice: str = Field(
        default="alloy",
        validation_alias="HOLIX_TTS_VOICE",
    )
    voice_tts_sample_rate: int = Field(
        default=24000,
        validation_alias="HOLIX_TTS_SAMPLE_RATE",
        description="Sample rate of raw PCM from the TTS server (OpenAI pcm is 24000).",
    )

    # Logging
    log_level: str = Field(
        default="INFO",
        validation_alias=AliasChoices("HOLIX_LOG_LEVEL", "LOG_LEVEL"),
    )
    log_debug_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices("HOLIX_LOG_DEBUG", "LOG_DEBUG"),
    )
    log_max_bytes: int = Field(
        default=10_485_760,
        validation_alias=AliasChoices("HOLIX_LOG_MAX_BYTES", "LOG_MAX_BYTES"),
    )
    log_backup_count: int = Field(
        default=10,
        validation_alias=AliasChoices("HOLIX_LOG_BACKUP_COUNT", "LOG_BACKUP_COUNT"),
    )
    log_rotation_days: int = Field(
        default=14,
        validation_alias=AliasChoices("HOLIX_LOG_ROTATION_DAYS", "LOG_ROTATION_DAYS"),
    )

    model_config = SettingsConfigDict(
        case_sensitive=False,
        extra="ignore",
    )

    @property
    def is_production(self) -> bool:
        return self.holix_env.strip().lower() == "production"

    @property
    def is_development(self) -> bool:
        return not self.is_production

    @property
    def effective_require_auth(self) -> bool:
        if self.is_production:
            return True
        return self.require_auth

    def cors_origin_list(self) -> list[str]:
        raw = self.cors_origins.strip()
        if not raw or raw == "*":
            return ["*"] if not self.is_production else []
        return [o.strip() for o in raw.split(",") if o.strip()]


settings = Settings()
