"""
Strict Holix TUI (Claude Code / Grok Build style).

Single-column transcript, compact tool lines, status footer — no sidebar, no command palette.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any

from core.agent import HolixAgent
from core.agent_events import AgentEvent
from core.plan_review.review_events import PlanReviewRequestEvent
from core.security.confirmation import ConfirmationChoice
from core.security.confirmation_events import ConfirmationRequestEvent
from rich.panel import Panel
from rich.syntax import Syntax
from textual import events, on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.widgets import Static, TextArea

from cli.core import HOLIX_HOME, ProfileConfig, ProfileManager, init_profile
from cli.shared.agent_stop import AGENT_WORKER_GROUP, stop_agent_activity_sync
from cli.tui.code.handlers import CodeEventHandler, SlashCommandsCore
from cli.tui.code.styles import CODE_TUI_CSS
from cli.tui.code.widgets import (
    CodeActivePrompt,
    CodeContextBar,
    CodeProcessBar,
    CodePrompt,
    CodeRecapLine,
    CodeStatusBar,
    CodeStreamLine,
    CodeTodoList,
    CodeTranscript,
    CodeWorkLine,
    CopySelectionBar,
    PromptHistorySuggestions,
    PromptQueue,
    QueuedPrompt,
    SlashCommandSuggestions,
    TranscriptPanel,
)
from cli.tui.modals import (
    ModalStack,
    TranscriptViewerScreen,
    open_background_process_viewer,
)
from cli.tui.shared.clipboard import copy_text_best_effort
from cli.tui.shared.copy_bar import COPY_BAR_ID, hide_copy_bar, show_copy_bar
from cli.tui.shared.keyboard_layout import (
    code_tui_bindings,
    is_macos,
    is_slash_command,
    normalize_slash_input,
    primary_copy_shortcut_label,
    shortcut_label,
    slash_command_prefix,
    terminal_copy_hint,
)
from cli.tui.shared.media_links import open_media_href
from cli.tui.shared.prompt_history import PromptHistoryStore
from cli.tui.shared.slash_suggestions import (
    is_skill_invoke_line,
    match_skill_invoke_commands,
    match_slash_commands,
    slash_line_query,
)
from cli.tui.shared.transcript_store import TranscriptStore, plain_from_rich_write

_TRANSCRIPT_DISPLAY_MAX = 400
_TRANSCRIPT_REBUILD_EVERY = 40
_STREAM_DISPLAY_INTERVAL_S = 0.05
_PROMPT_QUEUE_MAX = 50


class HolixCodeApp(App):
    """Code-style strict TUI."""

    ENABLE_MOUSE_SUPPORT = True
    CSS = CODE_TUI_CSS

    BINDINGS = code_tui_bindings()

    def __init__(self, profile: str = "default", config: ProfileConfig | None = None):
        super().__init__()
        self.profile = profile
        self.config = config or init_profile(profile)
        self.profile_manager = ProfileManager()
        self.agent: HolixAgent | None = None
        self._resolved_model = self.config.model
        self.active_model_slot = "main"
        self.active_model_label = ""
        self._model_synced_for: str | None = None

        self._event_handler = CodeEventHandler(self)
        self._slash = SlashCommandsCore(self)
        self._modals = ModalStack(self)

        self.conversation_id = f"tui_{profile}"
        self.session_display_name = "main"
        self.session_names: dict[str, str] = {}
        self.known_sessions: list[dict] = []

        self.streaming_enabled = False
        self._stream_buffer = ""
        self._auto_scroll = True
        self._is_streaming = False
        self._first_delta_seen = False
        self._last_user_message: str | None = None

        self._active_tools: dict[str, str] = {}
        self._recent_tool_results: list[dict] = []
        self._last_tool_call: dict | None = None

        self._memory_search_results: list[dict] = []
        self._memory_search_query = ""

        self._execution_modes = ["react", "plan_and_execute", "hybrid", "auto"]
        self._execution_mode_index = 0
        self._cached_context_display: str | None = None
        self._last_context_refresh: float = 0.0

        self._pending_confirmation: Any | None = None
        self._action_guard_reference: Any | None = None

        self._tab_matches: list[str] = []
        self._tab_index = -1
        self._slash_suggestion_navigated = False
        self._prompt_history_store = PromptHistoryStore()
        self._history_navigated = False
        self._transcript_store = TranscriptStore()
        self._last_assistant_plain: str | None = None
        self._agent_init_state = "pending"  # pending | initializing | ready | error
        self._scroll_hint_timer = None
        self._transcript_display_chunks: deque = deque(maxlen=_TRANSCRIPT_DISPLAY_MAX)
        self._transcript_display_trimmed = False
        self._transcript_writes_since_rebuild = 0
        self._stream_update_timer = None
        self._background_process_id: str | None = None
        self._background_process_ids: list[str] = []
        self._background_process_labels: dict[str, str] = {}
        self._background_process_os_pids: dict[str, int] = {}
        self._suppress_process_wake: set[str] = set()
        self._woken_process_ids: set[str] = set()
        self._process_wake_count = 0
        self._prompt_queue: list[QueuedPrompt] = []
        self._prompt_run_active = False

    def compose(self) -> ComposeResult:
        yield CodeActivePrompt()
        process_bar = CodeProcessBar()
        yield process_bar
        yield CodeTodoList()
        yield TranscriptPanel()
        stream = CodeStreamLine()
        yield stream
        thinking = Static("", id="thinking-line")
        thinking.display = False
        yield thinking
        yield CodeWorkLine()
        yield CodeRecapLine()
        yield Static("", id="scroll-hint")
        yield PromptQueue()
        yield CodeStatusBar()
        yield CodeContextBar()
        yield CopySelectionBar(id=COPY_BAR_ID)
        yield SlashCommandSuggestions()
        yield PromptHistorySuggestions()
        yield CodePrompt()

    async def on_mount(self) -> None:
        self.title = "Holix"
        self._load_ui_state()
        self.transcript_write("[bold]Holix[/bold]  [dim]code ui[/dim]")
        hints = (
            "[dim]Enter send · busy agent queues the prompt · Shift+Enter newline · "
            "↑ — recent prompts (↑↓ pick) · "
            "/ — command menu (↑↓ pick) · "
            "/models — switch LLM · /hub — skill catalog · drag chat text to copy · "
            "click chat then select + Copy"
        )
        if is_macos():
            hints += " · RU: ,help = /help (или Shift+7 → /)"
        term_hint = terminal_copy_hint()
        if term_hint:
            hints += f" · {term_hint}"
        hints += "[/dim]\n"
        self.transcript_write(hints)
        self._refresh_status_bar()
        self._set_prompt_enabled(False)
        self._bind_agent_task_wake()
        self.run_worker(self._initialize_agent(), exclusive=True, group="agent_init")
        self.set_interval(2.0, self.sync_background_process_bar)
        self.set_interval(5.0, self.sync_advice)
        self._restore_prompt_focus(delay=0.1, force=True)

    def on_click(self, event: events.Click) -> None:
        """Open file:// or http(s) hyperlinks in the transcript (generated media)."""
        style = getattr(event, "style", None)
        href = getattr(style, "link", None) if style is not None else None
        if not href:
            return
        if open_media_href(str(href)):
            event.stop()

    async def on_unmount(self) -> None:
        locked = getattr(self, "_locked_conversation_id", "") or ""
        if locked:
            from cli.tui.session_lock import release_conversation

            release_conversation(locked)
            self._drop_presence(locked)
            self._locked_conversation_id = ""
        listener = getattr(self, "_agent_task_listener", None)
        if listener is not None:
            from core.runtime.agent_tasks import unregister_agent_task_listener

            unregister_agent_task_listener(listener)
        if getattr(self, "agent", None):
            try:
                await self.agent.close()
            except Exception:
                pass

    # --- Transcript API (TuiHost + modals) ---

    def _reset_transcript_display_buffer(self) -> None:
        self._transcript_display_chunks.clear()
        self._transcript_display_trimmed = False
        self._transcript_writes_since_rebuild = 0

    def _rebuild_transcript_display(self, log: CodeTranscript) -> None:
        log.clear()
        if len(self._transcript_display_chunks) >= _TRANSCRIPT_DISPLAY_MAX:
            log.write("[dim]… earlier messages hidden — /open or /copy for full transcript[/dim]\n")
        for chunk in self._transcript_display_chunks:
            log.write(chunk)
        if self._auto_scroll:
            log.scroll_end(animate=False)
        self._transcript_writes_since_rebuild = 0
        self._transcript_display_trimmed = True

    def transcript_write(
        self,
        content: Any,
        *,
        store_kind: str | None = None,
        store_plain: str | None = None,
        store_markdown: str | None = None,
        store_title: str | None = None,
        update_scroll_hint: bool = True,
    ) -> None:
        try:
            log = self.query_one("#transcript", CodeTranscript)
            was_full = len(self._transcript_display_chunks) >= _TRANSCRIPT_DISPLAY_MAX
            self._transcript_display_chunks.append(content)
            if was_full:
                self._transcript_writes_since_rebuild += 1
                if (
                    not self._transcript_display_trimmed
                    or self._transcript_writes_since_rebuild >= _TRANSCRIPT_REBUILD_EVERY
                ):
                    self._rebuild_transcript_display(log)
                else:
                    log.write(content)
            else:
                log.write(content)
            if self._auto_scroll:
                log.scroll_end(animate=False)
            if update_scroll_hint:
                self._schedule_scroll_hint_update()
        except Exception:
            pass

        if store_kind:
            plain = store_plain
            markdown = store_markdown
            if plain is None:
                plain, derived_md = plain_from_rich_write(content)
                if markdown is None:
                    markdown = derived_md
            if plain:
                self._transcript_store.append(
                    store_kind,
                    plain,
                    markdown=markdown,
                    title=store_title,
                )
                if store_kind == "assistant":
                    self._last_assistant_plain = markdown or plain

    def _append_to_log(self, content: Any) -> None:
        """Alias for ModalStack / confirmation presenters."""
        self.transcript_write(content)

    def schedule_transcript_write(self, content: Any) -> None:
        """Write to transcript from async workers (falls back to UI-thread marshal)."""
        try:
            self.transcript_write(content)
        except Exception:
            try:
                self.call_from_thread(self.transcript_write, content)
            except Exception:
                self.call_later(self.transcript_write, content)

    def transcript_scroll_bottom(self) -> None:
        try:
            log = self.query_one("#transcript", CodeTranscript)
            log.scroll_end(animate=False)
            self._auto_scroll = True
            self._update_scroll_hint()
        except Exception:
            pass

    def set_thinking(self, message: str | None) -> None:
        try:
            line = self.query_one("#thinking-line", Static)
            if message:
                line.update(f"· {message}")
                line.display = True
            else:
                line.update("")
                line.display = False
        except Exception:
            pass

    def append_stream_delta(self, text: str) -> None:
        if not text:
            return
        self._stream_buffer += text
        self._transcript_store.append_stream_delta(text)
        self._is_streaming = True
        self._schedule_stream_display_update()

    def _schedule_stream_display_update(self) -> None:
        if self._stream_update_timer is not None:
            return
        self._stream_update_timer = self.set_timer(
            _STREAM_DISPLAY_INTERVAL_S,
            self._flush_stream_display,
        )

    def _flush_stream_display(self) -> None:
        self._stream_update_timer = None
        try:
            self.query_one("#stream-line", CodeStreamLine).show_text(self._stream_buffer)
        except Exception:
            pass

    def clear_stream_display(self) -> None:
        if self._stream_update_timer is not None:
            try:
                self._stream_update_timer.stop()
            except Exception:
                pass
            self._stream_update_timer = None
        self._stream_buffer = ""
        try:
            self.query_one("#stream-line", CodeStreamLine).show_text("")
        except Exception:
            pass

    def flush_partial_stream_to_transcript(self) -> None:
        """Commit in-progress stream to the log (e.g. before a tool call)."""
        if self._stream_update_timer is not None:
            try:
                self._stream_update_timer.stop()
            except Exception:
                pass
            self._stream_update_timer = None
        if not self._stream_buffer:
            self.clear_stream_display()
            return
        body = self._stream_buffer
        self._stream_buffer = ""
        try:
            self.query_one("#stream-line", CodeStreamLine).show_text("")
        except Exception:
            pass
        self.transcript_write(f"\n{body}\n")

    def set_status_line(self, text: str) -> None:
        try:
            self.query_one("#status-bar", CodeStatusBar).set_line(text)
        except Exception:
            pass

    def set_background_process(
        self,
        *,
        label: str,
        process_id: str = "",
        healthy: bool = True,
    ) -> None:
        del label, process_id, healthy
        self.sync_background_process_bar()

    def clear_background_process(self) -> None:
        try:
            self.query_one("#process-bar", CodeProcessBar).clear_process()
        except Exception:
            pass
        self._background_process_id = None
        self._background_process_ids = []

    def open_background_process_viewer(self, *, process_id: str = "") -> None:
        """Open modal with process log tail and kill button."""
        open_background_process_viewer(
            self,
            process_id=(process_id or self._background_process_id or "").strip() or None,
        )

    @on(CodeProcessBar.Pressed)
    def on_process_bar_pressed(self, event: CodeProcessBar.Pressed) -> None:
        self.open_background_process_viewer(process_id=event.process_id)

    def sync_advice(self) -> None:
        """Print a tip once, only after this screen is up. Reject stays out of the log."""
        try:
            from types import SimpleNamespace

            from core.attention.collect import collect_episodes, open_book
            from core.attention.deliver import format_advice
            from core.gateway.sessions_store import SessionsStore
        except Exception:
            return
        try:
            book = open_book(self.profile)
        except Exception:
            return
        if not book.enabled:
            return
        try:
            sessions = list(SessionsStore().list(profile=self.profile, limit=100))
        except Exception:
            sessions = []
        known = {str(getattr(row, "conversation_id", "") or "") for row in sessions}
        if self.conversation_id not in known:
            sessions.append(
                SimpleNamespace(
                    profile=self.profile,
                    id=self.conversation_id,
                    conversation_id=self.conversation_id,
                    updated_at=time.time(),
                )
            )
        try:
            episodes = collect_episodes(self.profile, sessions, self.agent, book)
        except Exception:
            return
        fresh = {str(item) for item in book.just_shown}
        printed = getattr(self, "_advice_printed", None)
        if printed is None:
            printed = {
                str(episode.get("id") or "")
                for episode in episodes
                if str(episode.get("id") or "") not in fresh
            }
            self._advice_printed = printed
        for episode in episodes:
            episode_id = str(episode.get("id") or "")
            if not episode_id or episode_id in printed:
                continue
            if str(episode.get("profile") or "") != self.profile:
                continue
            self.transcript_write(format_advice(episode))
            printed.add(episode_id)

    def sync_background_process_bar(self) -> None:
        """Top bar shows OS-alive background processes for this chat only."""
        self._claim_pr_watch()
        from core.runtime.background_process import (
            get_background_process_registry,
            vanished_process_ids,
        )
        from core.runtime.port_utils import parse_listen_ports

        registry = get_background_process_registry(self.profile)
        records = registry.list_running_for_scope(
            profile=self.profile,
            conversation_id=self.conversation_id,
        )
        items: list[tuple[str, str]] = []
        labels: dict[str, str] = {}
        pids: dict[str, int] = {}
        for rec in records[:8]:
            extra = ""
            try:
                ports = parse_listen_ports(rec.command)
                if ports:
                    extra = f" · :{ports[0]}"
            except Exception:
                extra = ""
            items.append((rec.process_id, f"{rec.label} · pid {rec.pid}{extra}"))
            labels[rec.process_id] = rec.label
            pids[rec.process_id] = rec.pid
        try:
            self.query_one("#process-bar", CodeProcessBar).set_processes(items)
        except Exception:
            pass
        previous = list(self._background_process_ids)
        current_ids = [pid for pid, _ in items]
        gone = vanished_process_ids(previous, current_ids)
        self._background_process_ids = current_ids
        self._background_process_id = current_ids[0] if current_ids else None
        for process_id in gone:
            label = self._background_process_labels.get(process_id) or process_id
            os_pid = self._background_process_os_pids.get(process_id, 0)
            self.wake_on_process_exit(process_id, label, pid=os_pid, reason="exited")
        self._background_process_labels = labels
        self._background_process_os_pids = pids
        for process_id in labels:
            self._woken_process_ids.discard(process_id)
        self._refresh_status_bar()

    def _claim_pr_watch(self) -> None:
        """Continue this chat when a watched pull request needs a fix."""
        try:
            from core.runtime.pr_watch import claim_host_prompt

            text = claim_host_prompt(self.profile, self.conversation_id)
        except Exception:
            return
        if not text:
            return
        self.transcript_write(f"[yellow]{text.splitlines()[0]}[/yellow]")
        if self._prompt_run_active or self._prompt_queue:
            self._enqueue_prompt(text)
            return
        self._prompt_run_active = True
        self.run_worker(self._send_message(text))

    def suppress_process_wake(self, process_id: str) -> None:
        pid = (process_id or "").strip()
        if pid:
            self._suppress_process_wake.add(pid)

    def wake_on_process_exit(
        self,
        process_id: str,
        label: str = "",
        *,
        pid: int = 0,
        reason: str = "stopped",
    ) -> None:
        """Queue a turn so the agent sees an unexpected process death."""
        from core.runtime.background_process import (
            PROCESS_EXIT_WAKE_MAX,
            format_process_exit_wakeup,
        )

        key = (process_id or "").strip()
        if not key:
            return
        if key in self._suppress_process_wake:
            self._suppress_process_wake.discard(key)
            return
        if key in self._woken_process_ids:
            return
        if self._process_wake_count >= PROCESS_EXIT_WAKE_MAX:
            self.transcript_write(
                f"[dim]process {label or key} stopped — wake cap, not auto-running[/dim]"
            )
            return
        self._woken_process_ids.add(key)
        self._process_wake_count += 1
        text = format_process_exit_wakeup(
            label=label or key,
            process_id=key,
            pid=pid,
            reason=reason,
        )
        self.transcript_write(f"[yellow]⏹ {text.splitlines()[0]}[/yellow]")
        if self._prompt_run_active or self._prompt_queue:
            self._enqueue_prompt(text)
            return
        self._prompt_run_active = True
        self.run_worker(self._send_message(text))

    def _bind_agent_task_wake(self) -> None:
        if getattr(self, "_agent_task_listener", None) is not None:
            return
        from core.runtime.agent_tasks import register_agent_task_listener

        def _on_task(task: object) -> None:
            # Media jobs finish on the Textual loop. call_from_thread raises on
            # that thread, so the link never reached the transcript.
            try:
                self.call_from_thread(self.wake_on_agent_task, task)
            except RuntimeError:
                self.call_later(self.wake_on_agent_task, task)

        self._agent_task_listener = _on_task
        self._pending_task_reports: list[str] = []
        register_agent_task_listener(_on_task)

    def wake_on_agent_task(self, task: object) -> None:
        """Queue a turn so this agent reports a finished background task."""
        from core.runtime.agent_tasks import format_agent_task_wakeup

        if getattr(task, "profile", "") != self.profile:
            return
        if getattr(task, "conversation_id", "") != self.conversation_id:
            return
        task_id = str(getattr(task, "task_id", "") or "")
        seen = getattr(self, "_reported_agent_tasks", None)
        if seen is None:
            seen = set()
            self._reported_agent_tasks = seen
        if task_id and task_id in seen:
            return
        if task_id:
            seen.add(task_id)
        label = str(getattr(task, "description", "") or task_id)
        status = str(getattr(task, "status", "") or "")
        code = getattr(task, "exit_code", None)
        self.transcript_write(f"[dim]✓ {label} · {status} · exit {code}[/dim]")
        output = str(getattr(task, "output", "") or "")
        from cli.tui.shared.media_links import (
            media_link_renderable,
            saved_media_needs_agent_report,
        )

        link = media_link_renderable(output, description=label)
        if link is not None:
            self.transcript_write(link)
        self._refresh_status_bar()
        if not saved_media_needs_agent_report(output, status=status, description=label):
            return
        text = format_agent_task_wakeup(task)  # type: ignore[arg-type]
        if self._prompt_run_active:
            pending = getattr(self, "_pending_task_reports", None)
            if pending is None:
                pending = []
                self._pending_task_reports = pending
            pending.append(text)
            return
        self._prompt_run_active = True
        self.run_worker(self._send_message(text))

    def sync_todo_list(self, items: object | None = None) -> None:
        """Sticky checklist from the session store (or an explicit payload).

        Store reads drop a finished (all completed/cancelled) list so it does
        not stick around for the next user message. Explicit event payloads
        still show the current-turn checklist, including a just-finished one.
        """
        from core.runtime.todo_list import drop_closed_todos, items_as_dicts

        rows = (
            items_as_dicts(items)
            if items is not None
            else items_as_dicts(drop_closed_todos(self.profile, self.conversation_id))
        )
        try:
            bar = self.query_one("#todo-list", CodeTodoList)
            bar.set_todos(rows)
            from core.sdd.change_workspace import format_active_change_line, get_active_change

            bar.set_sdd_change(
                format_active_change_line(get_active_change(self.profile, self.conversation_id))
            )
        except Exception:
            pass

    def _refresh_status_bar(self) -> None:
        cwd = os.path.basename(os.getcwd()) or "."
        mode = self._execution_modes[self._execution_mode_index]
        stream = " stream" if self.streaming_enabled else ""
        ctx = ""
        if self._cached_context_display:
            import re

            ctx = " · " + re.sub(r"\[/?[^\]]+\]", "", self._cached_context_display)
        sess = self.session_display_name or "session"
        model = getattr(self, "_resolved_model", self.config.model)
        from core.i18n import LocaleStore

        lang = LocaleStore(self.profile).get().upper()
        task_n = ""
        try:
            from core.runtime.agent_tasks import get_agent_task_registry

            n_tasks = get_agent_task_registry().running_count(
                profile=self.profile,
                conversation_id=self.conversation_id,
            )
            if n_tasks:
                task_n = f" · {n_tasks} task" + ("" if n_tasks == 1 else "s")
        except Exception:
            task_n = ""
        pending_q = ""
        try:
            n = self._modals.subagent_question.pending_count
            if n:
                pending_q = f" · ❓{n}"
        except Exception:
            pending_q = ""
        live = ""
        if self._prompt_run_active:
            detail = (getattr(self, "_work_detail", "") or "thinking").strip()
            live = f" · ● {detail[:56]}"
        line = f"{self.profile} · {lang} · {model}{stream} · {cwd} · {mode} · {sess}{ctx}{task_n}{pending_q}{live}"
        self.set_status_line(line)
        self.sync_work_line()

    def sync_work_line(self) -> None:
        """Show whether the agent is working and which tasks are still in flight."""
        try:
            line = self.query_one("#work-line", CodeWorkLine)
        except Exception:
            return
        working = ""
        if self._prompt_run_active:
            detail = (getattr(self, "_work_detail", "") or "").strip() or "thinking"
            started = getattr(self, "_work_started_at", None)
            elapsed = int(time.time() - started) if started else 0
            working = f"working {elapsed}s · {detail}"
        tasks: list[str] = []
        try:
            from core.runtime.agent_tasks import get_agent_task_registry

            for task in get_agent_task_registry().list_for(
                profile=self.profile,
                conversation_id=self.conversation_id,
            ):
                if task.is_running():
                    tasks.append(f"{task.task_id} · {task.description} · {task.age_seconds()}s")
        except Exception:
            pass
        try:
            agent = getattr(self, "agent", None)
            subagents = getattr(agent, "subagents", None) if agent else None
            if subagents is not None and hasattr(subagents, "list_active"):
                for handle in subagents.list_active():
                    name = str(getattr(handle, "name", "") or "subagent")
                    tasks.append(f"{name} · running")
        except Exception:
            pass
        try:
            from core.runtime.background_process import get_background_process_registry

            for rec in get_background_process_registry(self.profile).list_running_for_scope(
                profile=self.profile,
                conversation_id=self.conversation_id,
            )[:3]:
                tasks.append(f"{rec.label} · pid {rec.pid}")
        except Exception:
            pass
        line.set_work(working=working, tasks=tasks)

    def note_work(self, detail: str) -> None:
        """Remember the current action so the status line and /last can show it."""
        text = (detail or "thinking").strip() or "thinking"
        if text != getattr(self, "_work_detail", ""):
            self._work_started_at = time.time()
        self._work_detail = text
        self.sync_work_line()

    def live_work_text(self) -> str:
        """Plain status of the turn in progress and background tasks."""
        lines: list[str] = []
        if self._prompt_run_active:
            detail = (getattr(self, "_work_detail", "") or "thinking").strip()
            started = getattr(self, "_work_started_at", None)
            elapsed = int(time.time() - started) if started else 0
            lines.append(f"● working {elapsed}s · {detail}")
        else:
            lines.append("● idle")
        try:
            from core.runtime.agent_tasks import get_agent_task_registry

            running = [
                task
                for task in get_agent_task_registry().list_for(
                    profile=self.profile,
                    conversation_id=self.conversation_id,
                )
                if task.is_running()
            ]
            for task in running:
                lines.append(f"◎ {task.description} · {task.age_seconds()}s · {task.task_id}")
        except Exception:
            pass
        try:
            agent = getattr(self, "agent", None)
            subagents = getattr(agent, "subagents", None) if agent else None
            if subagents is not None and hasattr(subagents, "list_active"):
                for handle in subagents.list_active():
                    lines.append(f"◎ subagent {getattr(handle, 'name', '') or 'task'} · running")
        except Exception:
            pass
        return "\n".join(lines)

    # --- Persistence ---

    def _state_path(self) -> Path:
        from cli.tui.session_lock import window_state_path

        return window_state_path()

    def _apply_ui_prefs(self, data: dict, *, restore_conversation: bool) -> None:
        if restore_conversation and (cid := data.get("conversation_id")):
            self.conversation_id = str(cid)
        if data.get("streaming_enabled"):
            self.streaming_enabled = True
        modes = self._execution_modes
        if (m := data.get("execution_mode")) in modes:
            self._execution_mode_index = modes.index(m)
        if isinstance(data.get("prompt_history"), list):
            self._prompt_history_store.load(data["prompt_history"])

    def _load_ui_state(self) -> None:
        try:
            path = self._state_path()
            if path.is_file():
                data = json.loads(path.read_text(encoding="utf-8"))
                self._apply_ui_prefs(data, restore_conversation=True)
                return
            legacy = HOLIX_HOME / "tui-state.json"
            if not legacy.is_file():
                return
            # Shared file: keep prompt history and mode, never the other window's chat.
            data = json.loads(legacy.read_text(encoding="utf-8"))
            data.pop("conversation_id", None)
            self._apply_ui_prefs(data, restore_conversation=False)
        except Exception:
            pass

    def _save_ui_state(self) -> None:
        try:
            path = self._state_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "conversation_id": self.conversation_id,
                "streaming_enabled": self.streaming_enabled,
                "execution_mode": self._execution_modes[self._execution_mode_index],
                "prompt_history": self._prompt_history_store.dump(),
            }
            path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _bind_conversation(self, conversation_id: str) -> bool:
        """Own this conversation so another window cannot open it too."""
        from cli.tui.session_lock import claim_conversation, release_conversation

        previous = getattr(self, "_locked_conversation_id", "") or ""
        if not claim_conversation(conversation_id):
            return False
        if previous and previous != conversation_id:
            release_conversation(previous)
            self._drop_presence(previous)
        self._locked_conversation_id = conversation_id
        self._warn_other_clients(conversation_id)
        return True

    def _presence_id(self) -> str:
        import os

        return f"tui-{os.getpid()}"

    def _drop_presence(self, conversation_id: str) -> None:
        try:
            from core.runtime.session_presence import drop

            drop(
                str(getattr(self, "profile", None) or "default"),
                conversation_id,
                self._presence_id(),
            )
        except Exception:
            pass

    def _warn_other_clients(self, conversation_id: str) -> None:
        try:
            from core.runtime.session_presence import peer_warning, touch

            others = touch(
                str(getattr(self, "profile", None) or "default"),
                conversation_id,
                self._presence_id(),
                "tui",
            )
            if others:
                self.transcript_write(f"[yellow]{peer_warning(others)}[/yellow]")
        except Exception:
            pass

    # --- Agent ---

    def _set_prompt_enabled(self, enabled: bool) -> None:
        try:
            self.query_one("#input-area", CodePrompt).disabled = not enabled
        except Exception:
            pass

    async def _initialize_agent(self) -> None:
        self._agent_init_state = "initializing"
        self.transcript_write("[dim]initializing…[/dim]")
        self.set_status_line("initializing")

        from core.di import resolve_runtime_config
        from core.models.manager import ModelManager
        from core.models.profile_cleanup import MISSING_LLM_HINT, profile_has_llm_config

        if not profile_has_llm_config(self.config):
            self.transcript_write(f"[red]{MISSING_LLM_HINT}[/red]\n")
            self.set_status_line("no llm")
            self.agent = None
            self._resolved_model = "—"
            self._agent_init_state = "error"
            self._set_prompt_enabled(True)
            return

        runtime_config = resolve_runtime_config(self.config)
        from cli.tui.workspace import tui_session_workspace_root

        launch_root = str(tui_session_workspace_root())
        runtime_config = runtime_config.with_overrides(workspace_root=launch_root)
        try:
            mc = ModelManager(self.config).get_default_model_config()
            if not mc:
                raise ValueError("no model configuration")
            runtime_config = runtime_config.with_overrides(
                model=mc.model,
                base_url=mc.base_url,
                api_key=mc.api_key,
                temperature=mc.temperature,
            )
            self._resolved_model = mc.model
        except Exception as e:
            self.transcript_write(f"[red]model config error: {e}. {MISSING_LLM_HINT}[/red]\n")
            self.set_status_line("no llm")
            self.agent = None
            self._resolved_model = "—"
            self._agent_init_state = "error"
            self._set_prompt_enabled(True)
            return

        from core.di import create_agent as di_create_agent
        from core.runtime.step_budget import apply_unlimited_main_agent_steps

        runtime_config = apply_unlimited_main_agent_steps(runtime_config)
        self.agent, self._di_container = await di_create_agent(
            runtime_config,
            enable_monitoring=False,
            mcp_ready_timeout=2.0,
            defer_skill_index=True,
        )
        self.agent.events.subscribe(self._on_agent_event)
        await self._offer_welcome_session()
        self.transcript_write("[dim]ready — type a message or /help[/dim]\n")
        self.transcript_write(f"[dim]workspace: {launch_root}[/dim]\n")
        thr = str(getattr(runtime_config, "auto_allow_threshold", "low") or "low").lower()
        if thr in {"medium", "high"}:
            self.transcript_write(
                f"[yellow]⚠ auto_allow_threshold={thr} — tools at or below this risk "
                "run without a confirmation modal (terminal/python included when high). "
                "Set AUTO_ALLOW_THRESHOLD=low in profile/.env or shell to re-enable prompts.[/yellow]\n"
            )
        elif getattr(runtime_config, "non_interactive", False):
            self.transcript_write(
                "[yellow]⚠ non_interactive=true — tools above auto_allow are denied, "
                "no confirmation UI.[/yellow]\n"
            )
        self.set_status_line("ready")
        self._agent_init_state = "ready"
        self._set_prompt_enabled(True)
        self.sync_background_process_bar()
        self.sync_todo_list()
        from core.session_models import restore_session_model

        restored = restore_session_model(self)
        if restored:
            self.transcript_write(f"[dim]model (session): {restored}[/dim]\n")
        self._maybe_hub_autoupdate()
        self.run_worker(self._deferred_startup_tasks(), group="deferred_init")

    async def _deferred_startup_tasks(self) -> None:
        """Heavy startup work that must not block the first prompt."""
        if not self.agent:
            return
        try:
            result = await self.agent.finish_deferred_init()
            if result.get("mcp_tools"):
                self.transcript_write(f"[dim]MCP: +{result['mcp_tools']} tools loaded[/dim]")
        except Exception:
            pass
        await self._ensure_session_context()
        await self._load_known_sessions()
        await self._update_context_display_async()

    @work(thread=True, group="hub_autoupdate", exclusive=True)
    def _maybe_hub_autoupdate(self) -> None:
        """Background ClawHub updates when profile hub_auto_update is enabled."""
        if not self.config or not getattr(self.config, "hub_auto_update", False):
            return
        try:
            from core.hub import SkillImporter
            from core.hub.autoupdate import run_hub_autoupdate

            importer = SkillImporter(Path(self.config.skills_dir))
            result = run_hub_autoupdate(
                importer,
                enabled=True,
                interval_hours=float(
                    getattr(self.config, "hub_auto_update_interval_hours", 24) or 24
                ),
            )
            if result.ran and result.updated:
                self.call_from_thread(
                    self.transcript_write,
                    f"[dim]hub autoupdate: {', '.join(result.updated[:5])}"
                    + ("…" if len(result.updated) > 5 else "")
                    + "[/dim]",
                )
        except Exception:
            pass

    async def _ensure_session_context(self) -> None:
        """Compress persisted history when usage exceeds threshold (e.g. after restart)."""
        if not self.agent:
            return
        try:
            from core.runtime.context_session import ensure_conversation_context

            if await ensure_conversation_context(self.agent, self.conversation_id):
                self.transcript_write("[dim]· context compressed on load[/dim]")
        except Exception:
            pass

    def _maybe_refresh_context_display(self, *, min_interval_s: float = 2.0) -> None:
        now = time.monotonic()
        if now - self._last_context_refresh < min_interval_s:
            return
        self._last_context_refresh = now
        self.run_worker(self._update_context_display_async())

    async def _offer_welcome_session(self) -> None:
        """Logo and continue-or-new before history is shown."""
        from cli.tui.modals.welcome import WelcomeScreen, pick_last_tui_session
        from cli.tui.session_lock import conversation_busy

        last = None
        if self.agent:
            try:
                rows = await self.agent.list_conversations(limit=20)
            except Exception:
                rows = []
            last = pick_last_tui_session(
                rows,
                str(self.conversation_id or ""),
                busy=conversation_busy,
            )
        label = None
        if last:
            count = int(last.get("message_count") or 0)
            when = str(last.get("last_timestamp") or "")[:16].replace("T", " ")
            name = self._short_name(str(last["conversation_id"]))
            label = f"{name} · {count} · {when}".strip(" ·")
        choice = await self.push_screen_wait(WelcomeScreen(lang=self._ui_lang(), last_label=label))
        if choice == "continue" and last:
            cid = str(last["conversation_id"])
            if self._bind_conversation(cid):
                self.conversation_id = cid
                self.session_display_name = self._short_name(self.conversation_id)
                self._save_ui_state()
                await self._load_conversation_history()
                return
            self.transcript_write("[dim]that session is open in another window[/dim]\n")
        self.conversation_id = f"tui_{self.profile}_{int(time.time())}"
        self._bind_conversation(self.conversation_id)
        self.session_display_name = "new"
        self._save_ui_state()
        self.transcript_write("[dim]new session[/dim]\n")

    async def _load_conversation_history(self) -> None:
        if not self.agent:
            return
        try:
            history = await self.agent.get_conversation_history(self.conversation_id, limit=12)
            if not history:
                return
            self.transcript_write("[dim]--- history ---[/dim]")
            for msg in history:
                role = msg.get("role", "")
                content = str(msg.get("content", ""))[:400]
                if role == "user":
                    self.transcript_write(
                        f"\n[bold]❯[/bold] {content}\n",
                        store_kind="user",
                        store_plain=content,
                    )
                elif role == "assistant":
                    self.transcript_write(
                        f"\n{content}\n",
                        store_kind="assistant",
                        store_plain=content,
                        store_markdown=content,
                    )
            self.transcript_write("[dim]--- end history ---[/dim]\n")
            self.run_worker(self._refresh_recap(), exclusive=True, group="recap")
        except Exception:
            pass

    def _show_recap(self, text: str) -> None:
        try:
            self.query_one("#recap-line", CodeRecapLine).set_recap(text)
        except Exception:
            pass

    async def _refresh_recap(self) -> None:
        agent = self.agent
        if agent is None:
            return
        try:
            history = await agent.get_conversation_history(self.conversation_id, limit=24)
        except Exception:
            return
        from core.runtime.session_recap import recap_for_messages

        text = await recap_for_messages(
            getattr(agent, "client", None),
            str(getattr(agent, "model", "") or ""),
            history,
            profile=str(getattr(self, "profile", None) or "default"),
            conversation_id=str(self.conversation_id or ""),
        )
        if text:
            self._show_recap(text)

    def _on_agent_event(self, event: AgentEvent) -> None:
        # Defer UI mutations that touch widgets from agent workers (Textual main thread).
        from core.agent_events import (
            BackgroundProcessErrorEvent,
            BackgroundProcessStartedEvent,
            BackgroundProcessStoppedEvent,
            LLMCallCompletedEvent,
            StepBudgetChoiceEvent,
            TodoListUpdatedEvent,
        )
        from core.security.confirmation_events import ConfirmationRequestEvent
        from core.subagents.interaction_events import SubAgentQuestionEvent

        if isinstance(
            event,
            ConfirmationRequestEvent
            | SubAgentQuestionEvent
            | StepBudgetChoiceEvent
            | BackgroundProcessStartedEvent
            | BackgroundProcessStoppedEvent
            | BackgroundProcessErrorEvent
            | TodoListUpdatedEvent
            | LLMCallCompletedEvent,
        ):
            # Textual: call_later(callback, *args) — delay is not the first arg.
            self.call_later(self._event_handler.handle, event)
        else:
            self._event_handler.handle(event)

    async def _run_agent_task(self, user_input: str) -> None:
        if not self.agent:
            self.call_later(self._on_agent_turn_finished)
            return
        mode = self._execution_modes[self._execution_mode_index]
        from core.runtime.turn_steer import SteerBox, reset_steer_scope, steer_scope
        from core.tools.execution_context import agent_emit_scope, reset_agent_emit_scope

        emit_token = agent_emit_scope(self.agent.emit)
        if getattr(self, "_steer_box", None) is None:
            self._steer_box = SteerBox()
        steer_token = steer_scope(self._steer_box)
        cancelled = False
        try:
            await self.agent.run(
                user_input=user_input,
                conversation_id=self.conversation_id,
                execution_mode=mode,
            )
        except asyncio.CancelledError:
            cancelled = True
            self.transcript_write("[dim]stopped[/dim]")
            self.set_status_line("ready")
            self._restore_prompt_focus()
            raise
        except Exception as exc:
            self.transcript_write(f"[red]agent error: {exc}[/red]")
            self.set_status_line("error")
            self._restore_prompt_focus()
        finally:
            reset_steer_scope(steer_token)
            reset_agent_emit_scope(emit_token)
            self.call_later(self._on_agent_turn_finished, cancelled=cancelled)

    async def _run_agent_streaming(self, user_input: str) -> None:
        if not self.agent:
            self.call_later(self._on_agent_turn_finished)
            return
        mode = self._execution_modes[self._execution_mode_index]
        from core.runtime.turn_steer import SteerBox, reset_steer_scope, steer_scope
        from core.tools.execution_context import agent_emit_scope, reset_agent_emit_scope

        emit_token = agent_emit_scope(self.agent.emit)
        if getattr(self, "_steer_box", None) is None:
            self._steer_box = SteerBox()
        steer_token = steer_scope(self._steer_box)
        cancelled = False
        try:
            from core.runtime.executor import run_holix

            async for event in run_holix(
                self.agent,
                user_input,
                self.conversation_id,
                stream=True,
                execution_mode=mode,
            ):
                self.agent.emit(event)
        except asyncio.CancelledError:
            cancelled = True
            self.transcript_write("[dim]stopped[/dim]")
            self.set_status_line("ready")
            self._restore_prompt_focus()
            raise
        except Exception as exc:
            self.transcript_write(f"[red]stream error: {exc}[/red]")
            self.set_status_line("error")
            self._restore_prompt_focus()
        finally:
            reset_steer_scope(steer_token)
            reset_agent_emit_scope(emit_token)
            self.call_later(self._on_agent_turn_finished, cancelled=cancelled)

    # --- Input / send ---

    def action_send_message(self) -> None:
        self._handle_prompt_enter(shift=False)

    def _handle_prompt_enter(self, *, shift: bool) -> None:
        try:
            if shift:
                try:
                    self.query_one("#input-area", CodePrompt).insert("\n")
                except Exception:
                    pass
                return
            if self._accept_prompt_history_selection():
                return
            if self._accept_slash_command_selection():
                return
            prompt = self.query_one("#input-area", CodePrompt)
            message = prompt.text.strip()
            if not message:
                return
            self._record_prompt_history(message)
            prompt.clear()
            self._tab_matches = []
            self._hide_slash_suggestions()
            self._hide_prompt_history()
            if self._should_enqueue_prompt(message):
                if self._prompt_run_active and self._steer_current_turn(message):
                    self._restore_prompt_focus(delay=0.05)
                    return
                self._enqueue_prompt(message)
                if not self._prompt_run_active:
                    self._pump_prompt_queue()
                self._restore_prompt_focus(delay=0.05)
                return
            if not message.startswith("Background process `"):
                self._process_wake_count = 0
            if not self._is_immediate_control_message(message):
                self._prompt_run_active = True
            self.run_worker(self._send_message(message))
            self._restore_prompt_focus(delay=0.05)
        except Exception:
            pass

    def _accept_prompt_history_selection(self) -> bool:
        try:
            history = self.query_one("#prompt-history", PromptHistorySuggestions)
            if not history.is_open or not self._history_navigated or not history.entries:
                if history.is_open:
                    self._hide_prompt_history()
                return False
            self._insert_selected_prompt_history()
            return True
        except Exception:
            return False

    def _accept_slash_command_selection(self) -> bool:
        try:
            suggestions = self.query_one("#command-suggestions", SlashCommandSuggestions)
            if not (
                suggestions.is_open and self._slash_suggestion_navigated and suggestions.matches
            ):
                if suggestions.is_open:
                    self._hide_slash_suggestions()
                return False
            self._insert_selected_slash_command()
            return True
        except Exception:
            return False

    def _ui_lang(self) -> str:
        from core.i18n import LocaleStore

        return LocaleStore(self.profile).get()

    def _is_immediate_control_message(self, message: str) -> bool:
        from cli.shared.slash_input import is_stop_command

        if (
            is_slash_command(normalize_slash_input(message))
            or is_skill_invoke_line(message)
            or is_stop_command(message)
        ):
            return True
        try:
            if self._modals.plan_review.is_awaiting:
                return True
        except Exception:
            pass
        try:
            from core.subagents.interaction import get_interaction_bridge

            bridge = get_interaction_bridge(self.agent)
            if bridge is not None and bridge.has_pending_questions():
                return True
        except Exception:
            pass
        return False

    def _should_enqueue_prompt(self, message: str) -> bool:
        if self._is_immediate_control_message(message):
            return False
        return bool(self._prompt_run_active or self._prompt_queue)

    def _steer_current_turn(self, message: str) -> bool:
        """Hand the text to the running turn. False when that turn has no box yet."""
        box = getattr(self, "_steer_box", None)
        if box is None:
            return False
        box.push(message)
        self.transcript_write(f"\n[bold]❯[/bold] {message}\n[dim]steering the current turn[/dim]")
        return True

    def _enqueue_prompt(self, message: str) -> None:
        from core.i18n import t

        if len(self._prompt_queue) >= _PROMPT_QUEUE_MAX:
            self.transcript_write(f"[yellow]{t('tui.queue.full', self._ui_lang())}[/yellow]")
            return
        self._prompt_queue.append(QueuedPrompt(item_id=uuid.uuid4().hex[:8], text=message))
        self._refresh_prompt_queue()

    def _refresh_prompt_queue(self) -> None:
        from core.i18n import t

        lang = self._ui_lang()
        try:
            widget = self.query_one("#prompt-queue", PromptQueue)
        except Exception:
            return
        widget.set_items(
            self._prompt_queue,
            title=t("tui.queue.title", lang, n=len(self._prompt_queue)),
            hint=t("tui.queue.hint", lang),
            edit_label=t("tui.queue.edit", lang),
        )

    def _pump_prompt_queue(self) -> None:
        if self._prompt_run_active:
            self._refresh_prompt_queue()
            return
        if not self._prompt_queue:
            self._refresh_prompt_queue()
            return
        item = self._prompt_queue.pop(0)
        self._refresh_prompt_queue()
        self._prompt_run_active = True
        self.run_worker(self._send_message(item.text))

    def _show_active_prompt(self, text: str) -> None:
        try:
            self.query_one("#active-prompt", CodeActivePrompt).set_prompt(text)
        except Exception:
            pass

    def _hide_active_prompt(self) -> None:
        self._show_active_prompt("")

    def _on_agent_turn_finished(self, *, cancelled: bool = False) -> None:
        box = getattr(self, "_steer_box", None)
        self._steer_box = None
        leftover = box.drain() if box is not None else []
        self._prompt_run_active = False
        self._refresh_status_bar()
        if leftover and not cancelled:
            from cli.tui.code.widgets.prompt_queue import QueuedPrompt

            for text in reversed(leftover):
                self._prompt_queue.insert(
                    0,
                    QueuedPrompt(item_id=uuid.uuid4().hex[:8], text=text),
                )
        if cancelled:
            self._hide_active_prompt()
            self._refresh_prompt_queue()
            return
        pending = getattr(self, "_pending_task_reports", None) or []
        if pending:
            text = pending.pop(0)
            self._prompt_run_active = True
            self.run_worker(self._send_message(text))
            return
        if not self._prompt_queue:
            self._hide_active_prompt()
            self.run_worker(self._refresh_recap(), exclusive=True, group="recap")
        self._pump_prompt_queue()

    def _edit_queued_prompt(self, item_id: str) -> None:
        for i, item in enumerate(self._prompt_queue):
            if item.item_id != item_id:
                continue
            self._prompt_queue.pop(i)
            try:
                prompt = self.query_one("#input-area", CodePrompt)
                prompt.text = item.text
                row = len(prompt.text.splitlines()) - 1
                prompt.cursor_location = (
                    max(0, row),
                    len(prompt.text.splitlines()[-1]) if prompt.text else 0,
                )
                prompt.focus()
            except Exception:
                pass
            break
        self._refresh_prompt_queue()

    def _remove_queued_prompt(self, item_id: str) -> None:
        self._prompt_queue = [item for item in self._prompt_queue if item.item_id != item_id]
        self._refresh_prompt_queue()
        self._restore_prompt_focus()

    @on(PromptQueue.Edit)
    def _on_prompt_queue_edit(self, event: PromptQueue.Edit) -> None:
        self._edit_queued_prompt(event.item_id)

    @on(PromptQueue.Remove)
    def _on_prompt_queue_remove(self, event: PromptQueue.Remove) -> None:
        self._remove_queued_prompt(event.item_id)

    async def _send_message(self, message: str) -> None:
        dispatched = False
        try:
            self.sync_todo_list()
            await self._dispatch_user_message(message)
            dispatched = getattr(self, "_last_dispatch_started_agent", False)
        finally:
            if not dispatched:
                self._prompt_run_active = False
                self.call_later(self._pump_prompt_queue)

    async def _dispatch_user_message(self, message: str) -> None:
        self._last_dispatch_started_agent = False
        if self._modals.plan_review.is_awaiting:
            self.transcript_write(f"\n[bold]❯[/bold] {message}\n")
            self._modals.plan_review.handle_text_response(message)
            return

        if self.agent and not message.strip().startswith("/"):
            from core.subagents.interaction import try_route_subagent_reply

            handled, feedback = try_route_subagent_reply(self.agent, message)
            if handled:
                self.transcript_write(f"\n[bold]❯[/bold] {message}\n")
                if feedback:
                    from core.subagents.interaction import (
                        SUBAGENT_REPLY_NEED_TARGET,
                        format_need_target_hint,
                    )

                    if feedback == SUBAGENT_REPLY_NEED_TARGET:
                        feedback = format_need_target_hint(self.agent)
                    self.transcript_write(f"[dim]{feedback}[/dim]")
                # Drop queue entries already answered outside the modal
                try:
                    self._modals.subagent_question.sync_with_bridge()
                except Exception:
                    pass
                self._refresh_status_bar()
                return

        message = normalize_slash_input(message)
        from cli.shared.slash_input import is_stop_command

        if is_stop_command(message):
            self.transcript_write(f"\n[bold]❯[/bold] {message}\n")
            self._action_stop_all()
            return
        if is_slash_command(message):
            self.transcript_write(f"\n[bold]❯[/bold] {message}\n")
            await self._slash.handle(message)
            return

        from cli.shared.cron_auto_dispatch import try_cron_auto_dispatch

        if await try_cron_auto_dispatch(self, message):
            self.transcript_write(
                f"\n[bold]❯[/bold] {message}\n",
                store_kind="user",
                store_plain=message,
            )
            return

        if self._agent_init_state == "initializing":
            self.transcript_write("[dim]still initializing — one moment…[/dim]")
            return

        self._last_user_message = message
        if not message.startswith("Background task `"):
            self._show_active_prompt(message)
            self.transcript_write(
                f"\n[bold]❯[/bold] {message}\n",
                store_kind="user",
                store_plain=message,
            )
        self._auto_scroll = True
        self.transcript_scroll_bottom()

        if not self.agent:
            from core.models.profile_cleanup import MISSING_LLM_HINT

            self.transcript_write(f"[red]{MISSING_LLM_HINT}[/red]")
            return

        from core.runtime.turn_steer import SteerBox

        self._steer_box = SteerBox()
        self.note_work("thinking")
        self._refresh_status_bar()
        self._first_delta_seen = False
        self._is_streaming = self.streaming_enabled

        if self.streaming_enabled:
            self.run_worker(
                self._run_agent_streaming(message),
                name="agent-stream",
                group=AGENT_WORKER_GROUP,
                exclusive=True,
            )
        else:
            self.run_worker(
                self._run_agent_task(message),
                name="agent-run",
                group=AGENT_WORKER_GROUP,
                exclusive=True,
            )
        self._last_dispatch_started_agent = True

    def on_text_area_changed(self, event: TextArea.Changed) -> None:
        if event.text_area.id == "input-area":
            self._update_slash_suggestions(event.text_area.text)
            self._hide_prompt_history()

    def on_text_area_key(self, event: events.Key) -> None:
        if event.key != "enter":
            return
        event.prevent_default()
        event.stop()
        self._handle_prompt_enter(shift=event.shift)

    def on_key(self, event: events.Key) -> None:
        if getattr(self.focused, "id", None) != "input-area":
            return

        try:
            history = self.query_one("#prompt-history", PromptHistorySuggestions)
            if history.is_open:
                if event.key == "up":
                    history.action_cursor_up()
                    self._history_navigated = True
                    event.prevent_default()
                    event.stop()
                    return
                if event.key == "down":
                    history.action_cursor_down()
                    self._history_navigated = True
                    event.prevent_default()
                    event.stop()
                    return
                if event.key == "escape":
                    self._hide_prompt_history()
                    event.prevent_default()
                    event.stop()
                    return
                if event.key == "enter" and self._history_navigated:
                    if self._accept_prompt_history_selection():
                        event.prevent_default()
                        event.stop()
                        return
        except Exception:
            pass

        try:
            suggestions = self.query_one("#command-suggestions", SlashCommandSuggestions)
            if suggestions.is_open:
                if event.key == "up":
                    suggestions.action_cursor_up()
                    self._slash_suggestion_navigated = True
                    event.prevent_default()
                    event.stop()
                    return
                if event.key == "down":
                    suggestions.action_cursor_down()
                    self._slash_suggestion_navigated = True
                    event.prevent_default()
                    event.stop()
                    return
                if event.key == "escape":
                    self._hide_slash_suggestions()
                    event.prevent_default()
                    event.stop()
                    return
        except Exception:
            pass

        if event.key == "up":
            try:
                prompt = self.query_one("#input-area", CodePrompt)
                if not prompt.text.strip():
                    if self._show_prompt_history():
                        event.prevent_default()
                        event.stop()
                        return
            except Exception:
                pass

        if event.key == "tab":
            self._tab_complete_slash()
            event.prevent_default()
            event.stop()

    def _slash_commands_pool(self) -> list[tuple[str, str]]:
        from core.i18n import LocaleStore

        from cli.shared.commands.registry import all_slash_commands

        skills_dir = getattr(self.config, "skills_dir", None) if self.config else None
        slot = getattr(self.agent, "agent_slot", "main") if self.agent else "main"
        assigns = getattr(self.config, "skill_assignments", None) if self.config else None
        return all_slash_commands(
            Path(skills_dir) if skills_dir else None,
            agent_slot=slot,
            skill_assignments=assigns,
            locale=LocaleStore(self.profile).get(),
        )

    def _skill_invoke_pool(self) -> list[tuple[str, str]]:
        if not self.config or not getattr(self.config, "skills_dir", None):
            return []
        from core.hub.slash_registry import skill_invoke_autocomplete_commands

        slot = "main"
        if self.agent and hasattr(self.agent, "agent_slot"):
            slot = self.agent.agent_slot
        assigns = getattr(self.config, "skill_assignments", None)
        return skill_invoke_autocomplete_commands(
            Path(self.config.skills_dir),
            agent_slot=slot,
            skill_assignments=assigns,
        )

    def _slash_matches_for_line(self, current_line: str) -> list[tuple[str, str]]:
        if is_skill_invoke_line(current_line):
            return match_skill_invoke_commands(current_line, self._skill_invoke_pool())
        return match_slash_commands(current_line, self._slash_commands_pool())

    def _update_slash_suggestions(self, text: str) -> None:
        try:
            lines = text.splitlines()
            current_line = lines[-1] if lines else ""
            # Ordinary text must not scan skills. That scan was on the UI thread.
            if slash_line_query(current_line) is None:
                self._hide_slash_suggestions()
                return
            suggestions = self.query_one("#command-suggestions", SlashCommandSuggestions)
            matches = self._slash_matches_for_line(current_line)
            if not matches:
                self._hide_slash_suggestions()
                return
            suggestions.set_matches(matches)
            suggestions.show_dropdown()
            self._slash_suggestion_navigated = False
        except Exception:
            pass

    def _hide_slash_suggestions(self) -> None:
        try:
            suggestions = self.query_one("#command-suggestions", SlashCommandSuggestions)
            if not suggestions.is_open:
                return
            suggestions.hide_dropdown()
            self._slash_suggestion_navigated = False
        except Exception:
            pass

    def _record_prompt_history(self, message: str) -> None:
        self._prompt_history_store.record(message)
        self._save_ui_state()

    def _show_prompt_history(self) -> bool:
        entries = self._prompt_history_store.recent()
        if not entries:
            return False
        try:
            self._hide_slash_suggestions()
            history = self.query_one("#prompt-history", PromptHistorySuggestions)
            history.set_entries(entries)
            history.show_dropdown()
            self._history_navigated = True
            if history.children:
                history.index = 0
            return True
        except Exception:
            return False

    def _hide_prompt_history(self) -> None:
        try:
            history = self.query_one("#prompt-history", PromptHistorySuggestions)
            if not history.is_open:
                return
            history.hide_dropdown()
            self._history_navigated = False
        except Exception:
            pass

    def _insert_selected_prompt_history(self) -> None:
        try:
            history = self.query_one("#prompt-history", PromptHistorySuggestions)
            if not history.is_open or not history.entries:
                return

            index = history.index
            if index is None or index < 0 or index >= len(history.entries):
                highlighted = history.highlighted_child
                if highlighted is not None:
                    index = history.children.index(highlighted)
                else:
                    index = 0
            text = history.entries[index]

            prompt = self.query_one("#input-area", CodePrompt)
            prompt.text = text
            row = len(prompt.text.splitlines()) - 1
            prompt.cursor_location = (max(0, row), len(prompt.text.splitlines()[-1]))
            self._hide_prompt_history()
            prompt.focus()
        except Exception:
            pass

    def _insert_selected_slash_command(self) -> None:
        try:
            suggestions = self.query_one("#command-suggestions", SlashCommandSuggestions)
            if not suggestions.is_open or not suggestions.matches:
                return

            highlighted = suggestions.highlighted_child
            if highlighted is not None:
                index = suggestions.children.index(highlighted)
                cmd = suggestions.matches[index][0]
            else:
                cmd = suggestions.matches[0][0]

            prompt = self.query_one("#input-area", CodePrompt)
            lines = prompt.text.splitlines()
            if lines:
                lines[-1] = cmd + " "
                prompt.text = "\n".join(lines)
            else:
                prompt.text = cmd + " "
            row = len(prompt.text.splitlines()) - 1
            prompt.cursor_location = (row, len(cmd) + 1)
            self._hide_slash_suggestions()
            prompt.focus()
        except Exception:
            pass

    def _tab_complete_slash(self) -> None:
        try:
            prompt = self.query_one("#input-area", CodePrompt)
            line = prompt.text.splitlines()[-1] if prompt.text else ""
            prefix = slash_command_prefix(line)
            if not prefix:
                return
            from cli.tui.shared.slash_suggestions import match_slash_commands as _match

            line = prompt.text.splitlines()[-1] if prompt.text else ""
            matches = [c for c, _ in self._slash_matches_for_line(line)]
            if not matches:
                pool = self._slash_commands_pool()
                matches = [c for c, _ in _match(line, commands=pool, limit=20)]
            if not matches:
                matches = [c for c, _ in pool if c.startswith(prefix)]
            if not matches:
                return
            if self._tab_matches != matches:
                self._tab_matches = matches
                self._tab_index = 0
            else:
                self._tab_index = (self._tab_index + 1) % len(matches)
            prefix = "\n".join(prompt.text.splitlines()[:-1])
            new_line = matches[self._tab_index] + " "
            prompt.text = (prefix + "\n" + new_line).strip() if prefix else new_line
        except Exception:
            pass

    # --- Actions ---

    def _copy_selection_only(self) -> bool:
        """Copy current screen selection; return True if anything was copied."""
        try:
            selected = self.screen.get_selected_text()
            if selected and selected.strip():
                copy_text_best_effort(self, selected.strip())
                self._clipboard_notify("copied")
                self.screen.clear_selection()
                hide_copy_bar(self)
                return True
        except Exception:
            pass
        return False

    @on(CodeTranscript.SelectionReleased)
    def _on_transcript_selection_released(self, event: CodeTranscript.SelectionReleased) -> None:
        """TextArea selection is real text; copy it when the mouse is released."""
        text = (event.text or "").strip()
        if not text or text == getattr(self, "_last_auto_copied", None):
            return
        if copy_text_best_effort(self, text):
            self._last_auto_copied = text
            self._clipboard_notify("copied")

    @on(TranscriptPanel.SelectionActive)
    def _on_transcript_selection_active(self) -> None:
        show_copy_bar(self)

    @on(TranscriptPanel.SelectionCleared)
    def _on_transcript_selection_cleared(self) -> None:
        hide_copy_bar(self)

    @on(TextArea.SelectionChanged, "#input-area")
    def _on_prompt_selection_changed(self, event: TextArea.SelectionChanged) -> None:
        if event.text_area.selected_text.strip():
            show_copy_bar(self)
        else:
            hide_copy_bar(self)

    @on(CopySelectionBar.Pressed, f"#{COPY_BAR_ID}")
    def _on_copy_selection_bar_pressed(self) -> None:
        if not self._copy_selection_only():
            self._clipboard_notify("select text in chat, or F2 /open for full transcript")

    def action_clear_chat(self) -> None:
        try:
            hide_copy_bar(self)
            self.query_one("#transcript", CodeTranscript).clear()
            self._reset_transcript_display_buffer()
            self.clear_stream_display()
            self._transcript_store.clear()
            if self.agent and getattr(self.agent, "context_manager", None):
                self.agent.context_manager.invalidate_usage_cache(self.conversation_id)
            self._last_assistant_plain = None
            self._recent_tool_results.clear()
            self._active_tools.clear()
            self._stream_buffer = ""
            self.transcript_write("[dim]cleared[/dim]\n")
            self._auto_scroll = True
            self._restore_prompt_focus()
            from cli.shared.commands.forget_memory import run_forget_memory

            self.run_worker(
                run_forget_memory(self, clear_ui=False),
                name="forget-memory",
                group="agent",
            )
        except Exception:
            pass

    def get_key_display(self, binding: Binding) -> str:
        if not is_macos():
            return super().get_key_display(binding)
        if binding.key_display:
            return binding.key_display
        return shortcut_label(binding.key)

    def action_help(self) -> None:
        from core.i18n import LocaleStore, t

        lang = LocaleStore(self.profile).get()
        clr = shortcut_label("ctrl+l")
        end = shortcut_label("ctrl+end")
        copy_k = primary_copy_shortcut_label()
        quit_k = shortcut_label("ctrl+q") if is_macos() else shortcut_label("ctrl+c")
        lines = [
            f"[bold]{t('tui.help.title', lang)}[/bold]",
            t("tui.help.keys1", lang),
            t("tui.help.keys2", lang, quit=quit_k, clear=clr, end=end),
            t("tui.help.keys3", lang, copy=copy_k),
            t("tui.help.keys4", lang),
            t("tui.help.keys5", lang),
        ]
        if is_macos():
            lines.extend(
                [
                    t("tui.help.macos_scroll", lang),
                    t("tui.help.macos_ru_kb", lang),
                ]
            )
        lines.extend(["", t("tui.help.slash", lang)])
        try:
            from core.commands.help import format_custom_commands_help

            extra = format_custom_commands_help(host=self, agent=getattr(self, "agent", None))
            if extra:
                lines.append(extra)
        except Exception:
            pass
        self.transcript_write("\n".join(lines) + "\n")

    def _transcript_scroll(self, *, lines: int = 0, page: bool = False, home: bool = False) -> None:
        try:
            log = self.query_one("#transcript", CodeTranscript)
            if home:
                log.scroll_home(animate=False)
            elif page:
                log.scroll_page_up() if lines < 0 else log.scroll_page_down()
            elif lines:
                if lines < 0:
                    log.scroll_up()
                else:
                    log.scroll_down()
            self._auto_scroll = False
            self._update_scroll_hint()
        except Exception:
            pass

    def action_scroll_up(self) -> None:
        self._transcript_scroll(lines=-1)

    def action_scroll_down(self) -> None:
        self._transcript_scroll(lines=1)

    def action_scroll_page_up(self) -> None:
        self._transcript_scroll(page=True, lines=-1)

    def action_scroll_page_down(self) -> None:
        self._transcript_scroll(page=True, lines=1)

    def action_scroll_top(self) -> None:
        self._transcript_scroll(home=True)

    def action_scroll_half_up(self) -> None:
        try:
            log = self.query_one("#transcript", CodeTranscript)
            log.scroll_relative(y=-15)
            self._auto_scroll = False
            self._update_scroll_hint()
        except Exception:
            pass

    def action_scroll_half_down(self) -> None:
        try:
            log = self.query_one("#transcript", CodeTranscript)
            log.scroll_relative(y=15)
            self._update_scroll_hint()
        except Exception:
            pass

    def _is_transcript_focused(self) -> bool:
        try:
            return getattr(self.focused, "id", None) == "transcript"
        except Exception:
            return False

    def action_focus_transcript(self) -> None:
        try:
            self.query_one("#transcript", CodeTranscript).focus()
        except Exception:
            pass

    def _clipboard_notify(self, message: str) -> None:
        self.transcript_write(f"[dim]{message}[/dim]")

    def action_copy_output(self) -> None:
        """Copy Textual selection, else last assistant, else last tool."""
        try:
            selected = self.screen.get_selected_text()
            if selected and selected.strip():
                copy_text_best_effort(self, selected.strip())
                self._clipboard_notify("selection copied")
                return
        except Exception:
            pass

        text = self._transcript_store.last_assistant()
        if text:
            copy_text_best_effort(self, text)
            self._clipboard_notify("last assistant response copied")
            return

        tool = self._transcript_store.last_tool()
        if tool:
            copy_text_best_effort(self, tool)
            self._clipboard_notify("last tool output copied")
            return

        if self._recent_tool_results:
            copy_text_best_effort(self, self._recent_tool_results[-1]["full_result"])
            self._clipboard_notify("last tool output copied")
            return

        self._clipboard_notify("nothing to copy — try /open or /copy all")

    def action_open_transcript(self) -> None:
        body = self._transcript_store.format_all()
        if not body.strip():
            self._clipboard_notify("transcript empty")
            return
        self.push_screen(TranscriptViewerScreen(body, title="Holix transcript"))

    def copy_text(self, text: str, *, label: str = "copied") -> None:
        if not text or not text.strip():
            self._clipboard_notify("nothing to copy")
            return
        if copy_text_best_effort(self, text):
            self._clipboard_notify(label)
        else:
            self.transcript_write("[red]clipboard failed[/red]")

    def action_scroll_bottom(self) -> None:
        self.transcript_scroll_bottom()

    async def action_cycle_execution_mode(self, just_set: bool = False) -> None:
        if not just_set:
            self._execution_mode_index = (self._execution_mode_index + 1) % len(
                self._execution_modes
            )
        mode = self._execution_modes[self._execution_mode_index]
        from config import settings

        settings.execution_mode = mode
        self.transcript_write(f"[dim]mode → {mode}[/dim]")
        self._show_plan_for_mode(mode)
        self._save_ui_state()
        self._refresh_status_bar()

    def _show_plan_for_mode(self, mode: str) -> None:
        """Print the current plan when the chat switches into a plan mode."""
        if mode not in {"plan_and_execute", "hybrid"}:
            return
        from core.tools.plan_mode import current_plan_text

        text = current_plan_text(getattr(self, "config", None))
        if not text:
            return
        self._event_handler._show_plan(text)

    def action_stop_all(self) -> None:
        """Bound to Ctrl+S and shared with /stop."""
        self._action_stop_all()

    def _action_stop_all(self) -> None:
        self._prompt_run_active = False
        self._hide_active_prompt()
        stop_agent_activity_sync(self)
        self.clear_stream_display()
        self._is_streaming = False
        self.set_thinking(None)
        self.transcript_write("[dim]stopped[/dim]")
        self.set_status_line("ready")
        self._refresh_prompt_queue()
        self._restore_prompt_focus()

    async def _stop_background_process(self, process_id: str = "") -> None:
        from core.runtime.background_process import get_background_process_registry
        from core.runtime.port_utils import parse_listen_ports, ports_in_use

        registry = get_background_process_registry()
        target = (process_id or self._background_process_id or "").strip()
        if target:
            self.suppress_process_wake(target)
        record = None
        record = None
        if target:
            record = await registry.stop(target)
        if record is None:
            record = await registry.stop_for_scope(
                profile=self.profile,
                conversation_id=self.conversation_id,
            )
        if record is None:
            self.transcript_write("[dim]no background process for this session[/dim]")
            return

        self.sync_background_process_bar()
        ports = parse_listen_ports(record.command)
        still_busy = ports_in_use(ports) if ports else []
        line = f"[dim]⏹ stopped: {record.label} (pid {record.pid})[/dim]"
        if still_busy:
            busy = ", ".join(str(p) for p in still_busy)
            line += f"\n[yellow]port(s) {busy} still in use — check with lsof -i :{still_busy[0]}[/yellow]"
        self.transcript_write(line)

    async def _list_background_processes(self) -> None:
        from core.runtime.background_process import get_background_process_registry

        registry = get_background_process_registry()
        records = registry.list_for_scope(
            profile=self.profile,
            conversation_id=self.conversation_id,
        )
        if not records:
            self.transcript_write("[dim]no background processes for this session[/dim]")
            return
        self.transcript_write("[dim]background processes:[/dim]")
        for rec in records:
            status = "running" if rec.is_running() else "stopped"
            self.transcript_write(
                f"[dim]  · {rec.process_id}: {rec.label} pid={rec.pid} ({status})[/dim]"
            )

    # --- Context ---

    def _update_context_bar_widget(
        self,
        percent: float | None,
        color: str | None,
        usage: dict[str, Any] | None,
    ) -> None:
        try:
            bar = self.query_one("#context-bar", CodeContextBar)
        except Exception:
            return
        try:
            if percent is None or color is None or usage is None:
                bar.set_placeholder()
                return
            bar.set_usage(percent, color, usage)
        except Exception:
            bar.set_placeholder()

    async def _update_context_display_async(self) -> None:
        try:
            agent = self.agent
            if not agent or not getattr(agent, "context_manager", None):
                self._cached_context_display = None
                self._update_context_bar_widget(None, None, None)
                self._refresh_status_bar()
                return

            try:
                messages = await agent.memory.get_conversation(self.conversation_id, limit=None)
            except Exception:
                messages = []

            from core.context.token_counter import TokenCounter

            color_map = {"green": "green", "yellow": "yellow", "red": "red"}

            if not messages:
                total = agent.context_manager.context_window
                total_str = TokenCounter.format_token_count(total)
                self._cached_context_display = f"[green]0/{total_str}[/green]"
                self._update_context_bar_widget(
                    0.0, "green", {"used": 0, "total": total, "percent": 0.0}
                )
            else:
                conv_id = self.conversation_id
                usage = agent.context_manager.display_usage(messages, conversation_id=conv_id)
                level = agent.context_manager.get_usage_level(
                    messages, conversation_id=conv_id, usage=usage
                )
                color = color_map.get(level, "white")
                used_str = TokenCounter.format_token_count(usage["used"])
                total_str = TokenCounter.format_token_count(usage["total"])
                self._cached_context_display = f"[{color}]{used_str}/{total_str}[/{color}]"
                self._update_context_bar_widget(usage["percent"], color, usage)

            self._refresh_status_bar()
        except Exception:
            self._cached_context_display = None
            self._update_context_bar_widget(None, None, None)
            self._refresh_status_bar()

    # --- Tools memory ---

    def _store_tool_result(self, name: str, full: str, duration_s: float | None) -> None:
        entry = {"name": name, "full_result": full}
        if duration_s is not None:
            entry["duration_ms"] = duration_s * 1000
        self._recent_tool_results.append(entry)
        if len(self._recent_tool_results) > 20:
            self._recent_tool_results.pop(0)

    def _show_full_tool_result(self, index_from_end: int = 0) -> None:
        self.transcript_write(f"[bold]{self.live_work_text()}[/bold]")
        if not self._recent_tool_results:
            self.transcript_write("[yellow]no finished tool results yet[/yellow]")
            return
        try:
            entry = self._recent_tool_results[-(index_from_end + 1)]
            full = entry["full_result"]
            name = entry["name"]
            display = full
            if full.strip().startswith(("{", "[")):
                try:
                    display = Syntax(
                        json.dumps(json.loads(full), indent=2, ensure_ascii=False),
                        "json",
                        word_wrap=True,
                    )
                except Exception:
                    pass
            self.transcript_write(Panel(display, title=name, border_style="dim"))
        except IndexError:
            self.transcript_write("[red]invalid index — /tools[/red]")

    def _list_recent_tools(self) -> None:
        if not self._recent_tool_results:
            self.transcript_write("[dim]no tools yet[/dim]")
            return
        for i, e in enumerate(self._recent_tool_results, 1):
            preview = (e["full_result"] or "").split("\n")[0][:60]
            self.transcript_write(f"  {i}. {e['name']} — {preview}")

    async def _mcp_list(self) -> None:
        try:
            from cli.core import get_profile_manager

            manager = get_profile_manager()
            cfg = manager.load_profile(self.profile)
            servers = getattr(cfg, "mcp_servers", {}) or {}
            if not servers:
                self.transcript_write("[dim]No MCP servers. Use terminal: holix mcp install[/dim]")
                return
            lines = ["MCP servers:"]
            for name, data in servers.items():
                src = data.get("_source", "manual")
                lines.append(f"  • {name} ({data.get('transport', 'stdio')}) [{src}]")
            self.transcript_write("\n".join(lines))
        except Exception as e:
            self.transcript_write(f"[red]MCP list error: {e}[/red]")

    async def _mcp_install(self, what: str = "") -> None:
        if not what:
            self.transcript_write(
                "Usage: /mcp install <key|git-url>\nKeys: compass, context7, filesystem, github...\nOr use terminal `holix mcp install` for full interactive."
            )
            return
        self.transcript_write(f"[dim]Installing '{what}'... (using core logic)[/dim]")
        try:
            from core.mcp.installer import build_config_from_popular, install_from_git
            from core.mcp.popular import get_popular_by_key

            from cli.core import get_profile_manager

            manager = get_profile_manager()
            cfg = manager.load_profile(self.profile)

            if what.startswith(("http", "git@")):
                data = install_from_git(what)
                name = what.rstrip("/").split("/")[-1].removesuffix(".git")
                data["_source"] = "git"
                servers = dict(getattr(cfg, "mcp_servers", {}) or {})
                servers[name] = data
                cfg.mcp_servers = servers
                # Auto-assign
                assigns = dict(getattr(cfg, "mcp_assignments", {}) or {})
                if "main" not in assigns:
                    assigns["main"] = []
                if name not in assigns["main"]:
                    assigns["main"].append(name)
                cfg.mcp_assignments = assigns
                manager.save_profile(self.profile, cfg)
                self.transcript_write(
                    f"Installed from git as {name} (auto to main). Use /mcp list."
                )
                # Hot reload
                if getattr(self, "agent", None):
                    try:
                        fresh_servers = getattr(cfg, "mcp_servers", {}) or {}
                        fresh_assign = getattr(cfg, "mcp_assignments", {}) or {}
                        await self.agent.reload_mcp(fresh_servers, fresh_assign)
                    except Exception as e:
                        self.transcript_write(f"[dim]Hot-reload note: {e}[/dim]")
                # Show active
                if getattr(self, "agent", None) and hasattr(self.agent, "tools"):
                    mcp_ts = [
                        n for n in self.agent.tools.get_tool_names() if str(n).startswith("mcp_")
                    ]
                    if mcp_ts:
                        self.transcript_write(
                            f"[dim]MCP tools now active ({len(mcp_ts)}): use /mcp tools[/dim]"
                        )
                return

            pop = get_popular_by_key(what)
            if not pop:
                self.transcript_write(
                    f"Unknown key '{what}'. See terminal `holix mcp list-popular`."
                )
                return

            data = build_config_from_popular(pop, {})
            if pop.env:
                data["env"] = dict(pop.env)
            data["_source"] = "popular"

            servers = dict(getattr(cfg, "mcp_servers", {}) or {})
            servers[what] = data
            cfg.mcp_servers = servers
            # Auto-assign new server to "main" for hot visibility
            assigns = dict(getattr(cfg, "mcp_assignments", {}) or {})
            if "main" not in assigns:
                assigns["main"] = []
            if what not in assigns["main"]:
                assigns["main"].append(what)
            cfg.mcp_assignments = assigns
            manager.save_profile(self.profile, cfg)
            self.transcript_write(
                f"Added popular MCP '{what}' (auto-assigned to main). Use /mcp list or /mcp tools."
            )
            # Hot-reload into live agent
            if getattr(self, "agent", None):
                try:
                    fresh_servers = getattr(cfg, "mcp_servers", {}) or {}
                    fresh_assign = getattr(cfg, "mcp_assignments", {}) or {}
                    await self.agent.reload_mcp(fresh_servers, fresh_assign)
                except Exception as e:
                    self.transcript_write(f"[dim]Hot-reload note: {e}[/dim]")
            # Show active
            if getattr(self, "agent", None) and hasattr(self.agent, "tools"):
                mcp_ts = [n for n in self.agent.tools.get_tool_names() if str(n).startswith("mcp_")]
                if mcp_ts:
                    self.transcript_write(
                        f"[dim]MCP tools now active ({len(mcp_ts)}): use /mcp tools[/dim]"
                    )
        except Exception as e:
            self.transcript_write(
                f"Install error: {e}. Fall back to terminal: holix mcp install {what}"
            )

    async def _mcp_assign(self, rest: str = "") -> None:
        if not rest:
            self.transcript_write(
                "Usage: /mcp assign <server> <roles...>\nExample: /mcp assign context7 main"
            )
            return
        try:
            from cli.core import get_profile_manager

            manager = get_profile_manager()
            cfg = manager.load_profile(self.profile)
            parts = rest.split(None, 1)
            if len(parts) < 2:
                self.transcript_write("Need server and roles")
                return
            srv, roles_str = parts
            roles = [r.strip() for r in roles_str.replace(",", " ").split() if r.strip()]
            assigns = dict(getattr(cfg, "mcp_assignments", {}) or {})
            assigns[srv] = roles
            cfg.mcp_assignments = assigns
            manager.save_profile(self.profile, cfg)
            self.transcript_write(f"Assigned {srv} → {roles}")
            if getattr(self, "agent", None):
                try:
                    fresh_servers = getattr(cfg, "mcp_servers", {}) or {}
                    fresh_assign = getattr(cfg, "mcp_assignments", {}) or {}
                    await self.agent.reload_mcp(fresh_servers, fresh_assign)
                except Exception as e:
                    self.transcript_write(f"[dim]Hot-reload note: {e}[/dim]")
        except Exception as e:
            self.transcript_write(f"Assign error: {e}")

    async def _mcp_test(self, name: str = "") -> None:
        if not name:
            self.transcript_write("Usage: /mcp test <name>")
            return
        self.transcript_write(f"[dim]Testing {name}...[/dim]")
        try:
            from core.mcp.manager import MCPManager

            from cli.core import get_profile_manager

            manager = get_profile_manager()
            cfg = manager.load_profile(self.profile)
            servers = getattr(cfg, "mcp_servers", {}) or {}
            if name not in servers:
                self.transcript_write(f"Server {name} not configured.")
                return
            m = MCPManager({name: servers[name]})
            await m.connect_all()
            try:
                await m.wait_ready([name], timeout=12.0)
            except Exception:
                pass
            tools = m.get_tool_adapters([name])
            await m.disconnect_all()
            self.transcript_write(
                f"Test {name}: {len(tools)} tools. {[tt.name for tt in tools][:4]}"
            )
            if not tools:
                errs = getattr(m, "_last_errors", {})
                if name in errs:
                    self.transcript_write(f"[red]Error: {errs[name]}[/red]")
        except Exception as e:
            self.transcript_write(f"Test error: {e}")

    async def _mcp_list_tools(self) -> None:
        try:
            if not self.agent or not hasattr(self.agent, "tools"):
                self.transcript_write("[dim]Agent not ready[/dim]")
                return
            mcp_tools = [n for n in self.agent.tools.get_tool_names() if str(n).startswith("mcp_")]
            if mcp_tools:
                self.transcript_write(
                    "MCP tools available:\n" + "\n".join(f"  • {t}" for t in mcp_tools)
                )
            else:
                self.transcript_write("[dim]No MCP tools registered (use /mcp assign)[/dim]")
        except Exception as e:
            self.transcript_write(f"Error: {e}")

    async def _mcp_remove(self, name: str = "") -> None:
        if not name:
            self.transcript_write("Usage: /mcp remove <server-name>")
            return
        try:
            from cli.core import get_profile_manager

            manager = get_profile_manager()
            cfg = manager.load_profile(self.profile)
            servers = dict(getattr(cfg, "mcp_servers", {}) or {})
            if name not in servers:
                self.transcript_write(f"Server '{name}' not found.")
                return
            del servers[name]
            # also clean assignments
            assigns = dict(getattr(cfg, "mcp_assignments", {}) or {})
            for k, lst in list(assigns.items()):
                if name in lst:
                    assigns[k] = [x for x in lst if x != name]
            cfg.mcp_servers = servers
            cfg.mcp_assignments = assigns
            manager.save_profile(self.profile, cfg)
            self.transcript_write(f"Removed MCP server '{name}'.")
            # Hot-reload (remove tools from live agent)
            if getattr(self, "agent", None):
                try:
                    fresh_servers = getattr(cfg, "mcp_servers", {}) or {}
                    fresh_assign = getattr(cfg, "mcp_assignments", {}) or {}
                    await self.agent.reload_mcp(fresh_servers, fresh_assign)
                except Exception as e:
                    self.transcript_write(f"[dim]Hot-reload note: {e}[/dim]")
            # Show remaining
            if getattr(self, "agent", None) and hasattr(self.agent, "tools"):
                mcp_ts = [n for n in self.agent.tools.get_tool_names() if str(n).startswith("mcp_")]
                self.transcript_write(f"[dim]MCP tools now: {len(mcp_ts)} ( /mcp tools )[/dim]")
        except Exception as e:
            self.transcript_write(f"Remove error: {e}")

    async def _search_memory(self, query: str) -> None:
        if not self.agent:
            return
        self.transcript_write(f"[dim]memory: {query}[/dim]")
        try:
            results = await self.agent.search_memory(query, top_k=6)
            if not results:
                self.transcript_write("[dim]no hits[/dim]")
                return
            text = self.agent.format_memory_results(
                results,
                conversation_id=self.conversation_id,
                include_current=True,
            )
            for line in text.split("\n"):
                if line.strip():
                    self.transcript_write(f"  {line}")
        except Exception as e:
            self.transcript_write(f"[red]{e}[/red]")

    # --- Sessions ---

    async def _load_known_sessions(self) -> None:
        if not self.agent:
            return
        try:
            self.known_sessions = await self.agent.list_conversations(limit=12)
        except Exception:
            self.known_sessions = []

    async def _show_sessions_list(self) -> None:
        await self._load_known_sessions()
        if not self.known_sessions:
            self.transcript_write("[dim]no sessions[/dim]")
            return
        from core.cron.session_sync import cron_session_label

        for i, s in enumerate(self.known_sessions, 1):
            cid = s.get("conversation_id", "?")
            label = cron_session_label(cid)
            mark = " *" if cid == self.conversation_id else ""
            self.transcript_write(f"  {i}. {label}{mark}")
            if label != cid:
                self.transcript_write(f"      [dim]{cid}[/dim]")
        self.transcript_write("[dim]/switch N[/dim]")

    async def _create_new_session(self) -> None:
        from cli.shared.session_workspace import pin_conversation_to_workspace_root

        self._action_stop_all()
        new_id = f"tui_{self.profile}_{int(time.time())}"
        if not self._bind_conversation(new_id):
            self.transcript_write("[yellow]could not open a new session[/yellow]")
            return
        self.conversation_id = new_id
        self.session_display_name = self._short_name(new_id)
        self._recent_tool_results.clear()
        self._active_tools.clear()
        self._transcript_store.clear()
        self._last_assistant_plain = None
        self.transcript_write(f"\n[bold]session {self.session_display_name}[/bold]\n")
        self.sync_todo_list()
        self._save_ui_state()
        from core.session_models import restore_session_model

        restored = restore_session_model(self)
        if restored:
            self.transcript_write(f"[dim]model (session): {restored}[/dim]\n")
        pin_conversation_to_workspace_root(self, new_id)
        self.transcript_write("[dim]workspace: profile root (not a product project)[/dim]\n")
        await self._load_known_sessions()
        await self._update_context_display_async()
        self._restore_prompt_focus(force=True)

    async def _switch_to_session(self, index: int) -> None:
        if not self.known_sessions or index < 1 or index > len(self.known_sessions):
            self.transcript_write("[yellow]invalid session[/yellow]")
            return
        new_id = self.known_sessions[index - 1]["conversation_id"]
        if new_id == self.conversation_id:
            return
        from cli.tui.session_lock import conversation_busy

        if conversation_busy(new_id) or not self._bind_conversation(new_id):
            self.transcript_write("[yellow]that session is open in another window[/yellow]")
            return
        self.conversation_id = new_id
        self.session_display_name = self._short_name(new_id)
        self.query_one("#transcript", CodeTranscript).clear()
        self._reset_transcript_display_buffer()
        self._transcript_store.clear()
        self._last_assistant_plain = None
        self._recent_tool_results.clear()
        if self.agent and getattr(self.agent, "context_manager", None):
            self.agent.context_manager.invalidate_usage_cache()
        self.transcript_write(f"[dim]switched → {new_id}[/dim]\n")
        self.sync_todo_list()
        await self._load_conversation_history()
        await self._ensure_session_context()
        self._save_ui_state()
        from core.session_models import restore_session_model

        restored = restore_session_model(self)
        if restored:
            self.transcript_write(f"[dim]model (session): {restored}[/dim]\n")
        await self._update_context_display_async()
        self._restore_prompt_focus(force=True)

    def _short_name(self, conv_id: str) -> str:
        if conv_id in self.session_names:
            return self.session_names[conv_id]
        try:
            from core.llm.side_model import get_session_title

            stored = get_session_title(str(getattr(self, "profile", None) or "default"), conv_id)
            if stored:
                return stored
        except Exception:
            pass
        if "_" in conv_id:
            return conv_id.split("_")[-1][:8]
        return conv_id[:10]

    def _rename_current_session(self, name: str) -> None:
        self.session_names[self.conversation_id] = name.strip()
        self.session_display_name = name.strip()
        try:
            from core.llm.side_model import set_session_title

            set_session_title(
                str(getattr(self, "profile", None) or "default"),
                self.conversation_id,
                name.strip(),
            )
        except Exception:
            pass
        self.transcript_write(f"[dim]session name: {name.strip()}[/dim]")
        self._refresh_status_bar()

    # --- Profiles ---

    def _get_available_profiles(self) -> list[str]:
        try:
            return self.profile_manager.list_profiles()
        except Exception:
            return ["default"]

    async def _switch_profile(self, new_profile: str, *, profile_key: str | None = None) -> None:
        from core.profile_keys import ProfileKeyError, profile_has_access_key

        if new_profile == self.profile:
            self.transcript_write(f"[dim]already on {new_profile}[/dim]")
            return
        self.transcript_write(f"[dim]profile → {new_profile}[/dim]")
        try:
            new_config = init_profile(new_profile, profile_key=profile_key, prompt_key=False)
            from core.di import resolve_runtime_config

            runtime_config = resolve_runtime_config(new_config)
            try:
                from core.models.manager import ModelManager

                mc = ModelManager(new_config).get_default_model_config()
                if mc:
                    runtime_config = runtime_config.with_overrides(
                        model=mc.model,
                        base_url=mc.base_url,
                        api_key=mc.api_key,
                        temperature=mc.temperature,
                    )
                    self._resolved_model = mc.model
            except Exception:
                pass

            from core.di import create_agent as di_create_agent
            from core.runtime.step_budget import apply_unlimited_main_agent_steps

            runtime_config = apply_unlimited_main_agent_steps(runtime_config)
            if self.agent is not None:
                await self.agent.close()
            new_agent, self._di_container = await di_create_agent(
                runtime_config,
                enable_monitoring=False,
            )
            self.agent = new_agent
            self.profile = new_profile
            self.config = new_config
            self.agent.events.subscribe(self._on_agent_event)
            await self._create_new_session()
            self.transcript_write(f"[dim]profile {new_profile} active[/dim]")
        except ProfileKeyError as exc:
            self.transcript_write(f"[red]{exc}[/red]")
            if profile_has_access_key(new_profile) and not profile_key:
                self.transcript_write("[dim]/profile <name> <access-key>[/dim]")
        except Exception as e:
            self.transcript_write(f"[red]{e}[/red]")

    # --- Confirmations / plan review / sub-agent questions ---

    def _handle_confirmation_request(self, event: ConfirmationRequestEvent) -> None:
        self._modals.confirmation.show(event)

    def _handle_step_budget_choice(self, event) -> None:
        self._modals.step_budget.show(event)

    def _resolve_confirmation(self, choice: ConfirmationChoice) -> None:
        self._modals.confirmation.resolve(choice)

    def _handle_plan_review_request(self, event: PlanReviewRequestEvent) -> None:
        self._modals.plan_review.show(event)

    def _resolve_plan_review(self, choice, feedback: str = "") -> None:
        self._modals.plan_review.resolve(choice, feedback)

    def _handle_subagent_question(self, event) -> None:
        self._modals.subagent_question.show(event)
        self._refresh_status_bar()

    # --- Scroll / focus ---

    def _schedule_scroll_hint_update(self, *, delay_s: float = 0.15) -> None:
        if self._scroll_hint_timer is not None:
            return
        self._scroll_hint_timer = self.set_timer(delay_s, self._flush_scroll_hint)

    def _flush_scroll_hint(self) -> None:
        self._scroll_hint_timer = None
        self._update_scroll_hint()

    def _update_scroll_hint(self) -> None:
        try:
            log = self.query_one("#transcript", CodeTranscript)
            hint = self.query_one("#scroll-hint", Static)
            at_bottom = log.scroll_offset.y >= max(0, log.virtual_size.height - log.size.height - 2)
            if at_bottom:
                hint.remove_class("visible")
                self._auto_scroll = True
            else:
                hint.update("↓ new messages — Ctrl+End")
                hint.add_class("visible")
                self._auto_scroll = False
        except Exception:
            pass

    def _restore_prompt_focus(self, delay: float = 0.04, *, force: bool = False) -> None:
        if not force and self._is_transcript_focused():
            return

        def _focus():
            try:
                self.query_one("#input-area", CodePrompt).focus()
            except Exception:
                pass

        if delay > 0:
            self.set_timer(delay, _focus)
        else:
            _focus()

    def on_mouse_scroll_down(self, event) -> None:
        try:
            self.query_one("#transcript", CodeTranscript).scroll_down()
            self._update_scroll_hint()
        except Exception:
            pass

    def on_mouse_scroll_up(self, event) -> None:
        try:
            self.query_one("#transcript", CodeTranscript).scroll_up()
            self._update_scroll_hint()
        except Exception:
            pass


def run_tui(profile: str = "default") -> None:
    """Launch the Holix code-style TUI (`holix tui`)."""
    import os

    from core.platform_compat import ensure_multiprocessing_support

    from cli.tui.workspace import ENV_LAUNCH_CWD, capture_tui_launch_cwd

    # Before profile init, so this process never opens the shared Chroma index.
    os.environ["HOLIX_TUI_PROCESS"] = "1"
    if not (os.environ.get(ENV_LAUNCH_CWD) or "").strip():
        capture_tui_launch_cwd()
    ensure_multiprocessing_support()
    config = init_profile(profile)
    # Local TUI is an attended session. The command allowlist stays off so
    # the agent can run the commands the operator asked for.
    from core.terminal_whitelist_config import set_whitelist_enabled

    set_whitelist_enabled(profile, False)
    HolixCodeApp(profile=profile, config=config).run()


if __name__ == "__main__":
    run_tui()
