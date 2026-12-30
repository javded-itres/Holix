"""Per-chat MAX session state."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

from cli.tui.shared.transcript_store import TranscriptStore
from core.presenters.live_buffer import LiveTranscriptBuffer

from integrations.telegram.file_handler import SavedTelegramFile


@dataclass
class MaxChatSession:
    user_id: int
    profile: str
    conversation_id: str
    # This turn started from a voice note, so the reply is spoken too.
    reply_with_voice: bool = False
    bot_profile: str = "default"
    profile_manual_override: bool = False
    reply_user_id: int | None = None
    reply_chat_id: int | None = None
    chat_type: str = ""
    incoming_message_id: str | None = None
    execution_modes: list[str] = field(
        default_factory=lambda: ["react", "plan_and_execute", "hybrid", "auto"]
    )
    execution_mode_index: int = 0
    streaming_enabled: bool = True
    session_display_name: str = "main"
    known_sessions: list[dict] = field(default_factory=list)
    session_names: dict[str, str] = field(default_factory=dict)
    _memory_search_query: str = ""
    _memory_search_results: list[dict] = field(default_factory=list)
    _recent_tool_results: list[dict] = field(default_factory=list)
    _transcript_store: TranscriptStore = field(default_factory=TranscriptStore)
    live_message_id: str | None = None
    live_buffer: LiveTranscriptBuffer | None = None
    run_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    # Shared across ephemeral MaxHost instances so /stop cancels the live run.
    run_tasks: set[asyncio.Task] = field(default_factory=set)
    run_cancel: Any = None
    pending_plan_review_id: str | None = None
    pending_plan_phase: str = "approval"
    pending_confirmation_message_id: str | None = None
    pending_confirmation_message_ids: dict[str, str] = field(default_factory=dict)
    pending_plan_message_ids: list[str] = field(default_factory=list)
    approval_callback_tokens: dict[str, str] = field(default_factory=dict)
    plan_callback_tokens: dict[str, str] = field(default_factory=dict)
    process_callback_tokens: dict[str, str] = field(default_factory=dict)
    # process_id -> MAX message mid of process notice (pinned in groups when possible)
    background_process_message_ids: dict[str, str] = field(default_factory=dict)
    agent_task_message_ids: dict[str, str] = field(default_factory=dict)
    background_process_script_keys: dict[str, str] = field(default_factory=dict)
    process_log_watch_id: str | None = None
    process_log_watch_message_id: str | None = None
    process_log_watch_task: Any = None
    subagent_callback_tokens: dict[str, str] = field(default_factory=dict)
    subagent_reply_tokens: dict[str, str] = field(default_factory=dict)
    subagent_question_message_ids: dict[str, str] = field(default_factory=dict)
    posted_subagent_question_ids: set[str] = field(default_factory=set)
    subagent_reply_job_id: str | None = None
    subagent_pending_answer: str | None = None
    subagent_watch_job_id: str | None = None
    subagent_watch_message_id: str | None = None
    subagent_watch_task: Any = None
    pending_admin_broadcast: Any = None
    ui_subagent_types: list[str] = field(default_factory=list)
    ui_subagent_page: int = 0
    ui_subagent_current: str = ""
    ui_subagent_tools_view: bool = False
    ui_subagent_model_page: int = 0
    ui_subagent_confirm: str = ""
    pending_subagent_compose: str | None = None
    agent: Any = None
    ui_profiles: list[str] = field(default_factory=list)
    ui_sessions: list[dict] = field(default_factory=list)
    ui_sessions_page: int = 0
    ui_workspace_options: list[dict] = field(default_factory=list)
    ui_model_presets: list = field(default_factory=list)
    ui_providers: list = field(default_factory=list)
    ui_providers_page: int = 0
    ui_models_provider_idx: int | None = None
    ui_models_page: int = 0
    ui_models_pick_default: bool = False
    pending_files: list[SavedTelegramFile] = field(default_factory=list)
    active_model_slot: str = "main"
    active_model_label: str = ""
    _model_synced_for: str | None = None

    @property
    def execution_mode(self) -> str:
        return self.execution_modes[self.execution_mode_index]

    def bump_live_buffer(self) -> LiveTranscriptBuffer:
        buf = LiveTranscriptBuffer(
            profile=self.profile,
            mode=self.execution_mode,
            session_label=self.session_display_name,
        )
        buf.hydrate_todos(profile=self.profile, conversation_id=self.conversation_id)
        self.live_buffer = buf
        return buf
