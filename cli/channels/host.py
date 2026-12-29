"""One peer on one channel. Slash commands are the shared host commands."""

from __future__ import annotations

import asyncio
import os
import re
from typing import Any

from core.channels.contract import Channel, ChannelReply, InboundMessage
from core.host.command_menu import host_menu_commands
from core.i18n import host_locale

_RICH = re.compile(r"\[/?[a-zA-Z][^\[\]]*\]")
_PEER = re.compile(r"[^A-Za-z0-9._:-]+")


def plain_text(content: Any) -> str:
    return _RICH.sub("", str(content or "")).strip()


def safe_peer(peer_id: str) -> str:
    cleaned = _PEER.sub("-", (peer_id or "").strip())[:80].strip("-")
    if not cleaned:
        raise ValueError("peer_id is required")
    return cleaned


class ChannelDelivery:
    """``send_chat_files`` target for this peer."""

    def __init__(self, host: ChannelHost) -> None:
        self.host = host

    async def send_files(self, paths: list[str], *, caption: str = "") -> str:
        cleaned = [str(path).strip() for path in paths if str(path).strip()]
        self.host.files.extend(cleaned)
        note = caption.strip() or f"Sent {len(cleaned)} file(s)"
        self.host.transcript_write(note)
        return f"Sent {len(cleaned)} file(s)"


class ChannelHost:
    """AgentHost surface used by ``AgentCommands``."""

    def __init__(
        self,
        *,
        channel: Channel,
        profile: str,
        peer_id: str,
        agent_factory: Any,
    ) -> None:
        self.channel = channel
        self.profile = profile
        self.peer_id = safe_peer(peer_id)
        self._agent_factory = agent_factory
        self.agent: Any = None
        self.streaming_enabled = False
        self._execution_modes = ["react"]
        self._execution_mode_index = 0
        self.locale = "en"
        self._serial = 0
        self.conversation_id = self._conversation_id()
        self._lines: list[str] = []
        self.files: list[str] = []
        self._run_cancel: asyncio.Event | None = None
        self._advice_sink: Any = None
        self._bind_advice()

    def _bind_advice(self) -> None:
        from core.attention.deliver import format_advice, register_advice_sink

        if self._advice_sink is None:

            async def _push(episode: dict[str, Any]) -> None:
                if str(episode.get("profile") or "") != self.profile:
                    return
                if str(episode.get("conversation_id") or "") != self.conversation_id:
                    return
                await self.channel.send(
                    self.peer_id,
                    ChannelReply(text=format_advice(episode)[:3900]),
                )

            self._advice_sink = _push
        register_advice_sink(self.profile, self.conversation_id, self._advice_sink)

    def _conversation_id(self) -> str:
        base = f"ch_{self.channel.name}_{self.profile}_{self.peer_id}"
        if self._serial:
            return f"{base}_{self._serial}"
        return base

    def transcript_write(self, content: Any) -> None:
        text = plain_text(content)
        if text:
            self._lines.append(text)

    def take_reply(self) -> ChannelReply:
        text = "\n".join(self._lines).strip()
        files = list(self.files)
        self._lines = []
        self.files = []
        return ChannelReply(text=text, files=files)

    def run_worker(self, work: Any, **_kwargs: Any) -> None:
        if asyncio.iscoroutine(work):
            asyncio.create_task(work)

    def _refresh_status_bar(self) -> None:
        return None

    def action_help(self) -> None:
        lines = [f"/{cmd} — {desc}" for cmd, desc in self.commands()]
        self.transcript_write("\n".join(lines) or "no commands")

    def commands(self, locale: str | None = None) -> list[tuple[str, str]]:
        loc = locale or host_locale(self) or self.locale
        rows = list(host_menu_commands(loc))
        try:
            from core.extensions.agent_registry import agent_slash_commands

            for spec in agent_slash_commands():
                name = str(getattr(spec, "name", "") or "").lstrip("/")
                desc = str(getattr(spec, "description", "") or name)
                if name:
                    rows.append((name, desc))
        except Exception:
            pass
        return rows

    def action_clear_chat(self) -> None:
        self.transcript_write("chat cleared")

    def action_copy_output(self) -> None:
        self.transcript_write("copy is not available on this channel")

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
        self.transcript_write(f"mode {mode}")

    def _action_stop_all(self) -> None:
        if self._run_cancel is not None:
            self._run_cancel.set()
        self.transcript_write("stopped")

    def _create_new_session(self) -> None:
        self._serial += 1
        self.conversation_id = self._conversation_id()
        self.agent = None
        self._bind_advice()
        self.transcript_write("new session")

    def _show_sessions_list(self) -> None:
        self.transcript_write(self.conversation_id)

    def _switch_to_session(self, index: int) -> None:
        self.transcript_write(f"session {index}")

    def _rename_current_session(self, name: str) -> None:
        self.transcript_write(name)

    def _get_available_profiles(self) -> list[str]:
        return [self.profile]

    def _switch_profile(self, new_profile: str, *, profile_key: str | None = None) -> None:
        del profile_key
        self.profile = new_profile
        self.agent = None
        self.conversation_id = self._conversation_id()
        self._bind_advice()
        self.transcript_write(f"profile {new_profile}")

    def _search_memory(self, query: str) -> None:
        self.transcript_write(query)

    def _show_full_tool_result(self, index_from_end: int = 0) -> None:
        self.transcript_write(f"tool {index_from_end}")

    def _list_recent_tools(self) -> None:
        self.transcript_write("no tool list on this channel")

    def _resolve_confirmation(self, choice: Any) -> None:
        self.transcript_write(str(choice))

    def _resolve_plan_review(self, choice: Any, feedback: str = "") -> None:
        self.transcript_write(feedback or str(choice))

    async def dispatch(self, message: InboundMessage) -> ChannelReply:
        from cli.shared.commands.agent_commands import AgentCommands
        from cli.shared.slash_input import is_slash_command, is_stop_command, normalize_slash_input

        self.peer_id = safe_peer(message.peer_id)
        text = (message.text or "").strip()
        if not text:
            return ChannelReply(text="")
        normalized = normalize_slash_input(text)
        if is_stop_command(text) or is_stop_command(normalized):
            self._action_stop_all()
            return self.take_reply()
        if normalized.lower().startswith("/advice"):
            from core.attention.deliver import try_advice_command

            agent = self.agent
            if "accept" in normalized.lower() and agent is None:
                try:
                    agent = await self._ensure_agent()
                except Exception:
                    agent = self.agent
            note = await try_advice_command(self.profile, normalized, agent=agent)
            if note:
                self.transcript_write(note)
            return self.take_reply()
        if is_slash_command(normalized) or normalized.startswith("/"):
            await AgentCommands(self).handle(normalized)
            return self.take_reply()
        body = await self._run_agent(text)
        if body:
            self.transcript_write(body)
        return self.take_reply()

    async def _ensure_agent(self) -> Any:
        if self.agent is not None:
            return self.agent
        os.environ.setdefault("HOLIX_MESSENGER_HOST", self.channel.name or "channel")
        self.agent = await self._agent_factory(self.profile, self.conversation_id)
        return self.agent

    async def _run_agent(self, user_input: str) -> str:
        from core.tools.execution_context import (
            chat_delivery_scope,
            conversation_scope,
            profile_scope,
            reset_chat_delivery_scope,
            reset_conversation_scope,
            reset_profile_scope,
        )

        agent = await self._ensure_agent()
        bridge = ChannelDelivery(self)
        delivery = chat_delivery_scope(bridge)
        profile_token = profile_scope(self.profile)
        conversation_token = conversation_scope(self.conversation_id)
        cancel_event = asyncio.Event()
        self._run_cancel = cancel_event
        try:
            result = await agent.run(
                user_input=user_input,
                conversation_id=self.conversation_id,
                execution_mode=self._execution_modes[self._execution_mode_index],
            )
            return str(result or "").strip()
        finally:
            self._run_cancel = None
            reset_conversation_scope(conversation_token)
            reset_profile_scope(profile_token)
            reset_chat_delivery_scope(delivery)
