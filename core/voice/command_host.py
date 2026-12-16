"""Dialogue page as an AgentHost, so slash commands match Telegram."""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

from core.voice.live import VoiceEvent

logger = logging.getLogger(__name__)

_RICH = re.compile(r"\[/?[a-zA-Z][^\[\]]*\]")


def _plain(content: Any) -> str:
    return _RICH.sub("", str(content or "")).strip()


class DialogueCommandHost:
    """Runs ``AgentCommands`` and writes the answer into the live chat."""

    def __init__(self, session: Any) -> None:
        self.session = session
        self.streaming_enabled = True
        self._execution_modes = ["auto", "chat", "react", "plan_and_execute", "hybrid"]
        current = getattr(session, "execution_mode", "") or "auto"
        if current not in self._execution_modes:
            current = "auto"
        self._execution_mode_index = self._execution_modes.index(current)
        self.locale = "ru"
        self._recent_tool_results: list[dict[str, str]] = []
        self._memory_search_query = ""
        self._memory_search_results: list[Any] = []

    @property
    def agent(self) -> Any:
        return getattr(self.session.hooks, "_agent", None)

    @agent.setter
    def agent(self, value: Any) -> None:
        del value

    @property
    def profile(self) -> str:
        return str(getattr(self.session.hooks, "_profile", "") or "default")

    @profile.setter
    def profile(self, value: str) -> None:
        del value

    @property
    def conversation_id(self) -> str:
        return str(getattr(self.session, "conversation_id", "") or "voice")

    @property
    def workspace_root(self) -> str | None:
        cfg = getattr(self.agent, "config", None)
        root = getattr(cfg, "workspace_root", None) if cfg is not None else None
        return str(root) if root else None

    def transcript_write(self, content: Any) -> None:
        text = _plain(content)
        if text:
            self.session._emit_now(VoiceEvent(type="agent", text=text, final=True))

    def run_worker(self, work: Any, **_kwargs: Any) -> None:
        if asyncio.iscoroutine(work):
            asyncio.create_task(self._guard(work))

    async def _guard(self, work: Any) -> None:
        try:
            await work
        except Exception as exc:
            logger.exception("dialogue command worker failed")
            self.transcript_write(str(exc))

    def _refresh_status_bar(self) -> None:
        mode = self._execution_modes[self._execution_mode_index]
        self.session.set_execution_mode(mode)
        self.session._emit_now(VoiceEvent(type="cue", text=mode, state="mode"))

    def action_help(self) -> None:
        from holix_sdk.host import slash_commands_for_locale

        lines = [f"{cmd} — {desc}" for cmd, desc in slash_commands_for_locale(self.locale)]
        self.transcript_write("\n".join(lines) or "нет команд")

    def action_clear_chat(self) -> None:
        with self.session._fanout:
            self.session._story.clear()
        self.session._emit_now(VoiceEvent(type="replay"))
        self.session._emit_now(VoiceEvent(type="replay", final=True))
        self.transcript_write("Диалог очищен")

    def action_copy_output(self) -> None:
        self.transcript_write("Копирование в диалоге недоступно")

    def action_open_transcript(self) -> None:
        self.transcript_write(self.conversation_id)

    def copy_text(self, text: str, *, label: str = "copied") -> None:
        self.transcript_write(text or label)

    async def action_cycle_execution_mode(self, just_set: bool = False) -> None:
        if not just_set:
            self._execution_mode_index = (self._execution_mode_index + 1) % len(
                self._execution_modes
            )
        mode = self._execution_modes[self._execution_mode_index]
        self.session.set_execution_mode(mode)
        self.session._emit_now(VoiceEvent(type="cue", text=mode, state="mode"))
        self.transcript_write(f"Режим: {mode}")

    def _action_stop_all(self) -> None:
        asyncio.create_task(self.session.interrupt())
        self.transcript_write("Остановлено")

    def _create_new_session(self) -> None:
        import time

        new_id = f"voice-{self.profile}-{int(time.time())}"
        created = self.session.begin_conversation(new_id)
        self.transcript_write(f"Новая сессия {created}")

    def _show_sessions_list(self) -> None:
        self.transcript_write(self.conversation_id)

    def _switch_to_session(self, index: int) -> None:
        self.transcript_write(f"В диалоге одна живая сессия ({index}).")

    def _rename_current_session(self, name: str) -> None:
        self.transcript_write(name)

    def _get_available_profiles(self) -> list[str]:
        return [self.profile]

    def _switch_profile(self, new_profile: str, *, profile_key: str | None = None) -> None:
        del new_profile, profile_key
        self.transcript_write("Профиль диалога меняется в настройках приложения")

    def _search_memory(self, query: str) -> None:
        self.transcript_write(query)

    def _show_full_tool_result(self, index_from_end: int = 0) -> None:
        del index_from_end
        self.transcript_write("Нет сохранённого вывода инструмента")

    def _list_recent_tools(self) -> None:
        self.transcript_write("Нет списка инструментов")

    def _resolve_confirmation(self, choice: Any) -> None:
        from core.security.confirmation import ConfirmationChoice, get_action_guard

        allow = choice != ConfirmationChoice.DENY
        tool_id = next(iter(self.session._pending_tools), "")
        if tool_id:
            self.session.decide_tool(tool_id, allow)
            self.transcript_write("Действие разрешено" if allow else "Действие запрещено")
            return
        guard = get_action_guard(self.profile)
        if guard is not None and guard.resolve_confirmation_latest(choice):
            self.transcript_write("Подтверждение принято")
            return
        self.transcript_write("Нет действия, которое ждёт ответа")

    def _resolve_plan_review(self, choice: Any, feedback: str = "") -> None:
        review_id = next(iter(self.session._pending_plans), "")
        if not review_id:
            self.transcript_write("Нет плана, который ждёт ответа")
            return
        token = choice.value if hasattr(choice, "value") else str(choice)
        ok = self.session.decide_plan(review_id, token, feedback)
        self.session._pending_plans.discard(review_id)
        self.transcript_write("План принят" if ok else "Не удалось ответить на план")

    def _send_message(self, message: str) -> None:
        self.session.submit_text(message, self.session.execution_mode or "auto")
