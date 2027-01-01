"""Speech, agent, and TTS adapters for a live voice session."""

from __future__ import annotations

import asyncio
import logging
import os
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path

from core.agent_events import (
    AssistantDeltaEvent,
    ErrorEvent,
    FinalResponseEvent,
    ThinkingEvent,
    ToolCallErrorEvent,
    ToolCallResultEvent,
    ToolCallStartEvent,
)
from core.voice.live import VoiceCue, VoiceNote
from core.voice.pcm import pcm_to_wav, resample_pcm, wav_to_pcm

logger = logging.getLogger(__name__)


def _custom_agent(profile: str, name: str, agent: object | None = None) -> object | None:
    """The agent chosen for this turn (Agents tab), or None for the main agent.

    Custom types carry their own prompt/MCP/skills. A built-in type has no
    custom prompt here, but its profile MCP/skill bindings still apply.
    """
    from types import SimpleNamespace

    key = (name or "").strip().lower()
    if not key:
        return None
    try:
        from core.subagents.store import SubAgentTypeStore

        custom = SubAgentTypeStore(profile).get(key)
        if custom is not None:
            return custom
    except Exception:
        logger.debug("custom agent lookup failed: %s", key, exc_info=True)
    try:
        from core.subagents.registry import is_builtin_subagent

        if not is_builtin_subagent(key):
            logger.warning(
                "voice agent %r is not registered for profile %r; using the main agent",
                key,
                profile,
            )
            return None
        cfg = getattr(agent, "config", None)
        mcp = dict(getattr(cfg, "mcp_assignments", None) or {})
        skills = dict(getattr(cfg, "skill_assignments", None) or {})
        persona = ""
        try:
            from core.subagents.store import SubAgentOverlayStore

            overlay = SubAgentOverlayStore(profile).get(key)
            if overlay is not None and overlay.system_prompt:
                persona = overlay.system_prompt
        except Exception:
            persona = ""
        return SimpleNamespace(
            name=key,
            system_prompt=persona,
            mcp_servers=list(mcp.get(key) or []),
            mcp_inherit=key not in mcp,
            skills=list(skills.get(key) or []),
            skills_inherit=key not in skills,
        )
    except Exception:
        logger.debug("built-in agent lookup failed: %s", key, exc_info=True)
        return None


_SPOKEN = (
    "Live spoken conversation. Reply in the caller's language. "
    "The chat renders markdown, so a short reply may use paragraphs, lists, "
    "and emphasis. Keep it brief. Do not paste file paths or code.\n\n"
)
_SPOKEN_ACTION = (
    "Live spoken conversation with the same Holix agent and the same tools as Telegram. "
    "Call tools through the function-calling API for any real work: files, search, "
    "terminal, browser, images, messages, calendar, and every other registered tool. "
    "Do not write <execute>, XML, or a command as text — that does not run. "
    "Images and videos you generate appear in the chat by themselves. "
    "Do not paste their paths. "
    "When you finish, reply in the caller's language. "
    "The chat renders markdown. Keep the reply brief.\n\n"
)


class AgentVoiceHooks:
    """Transcribe an utterance, stream the Holix agent, then synthesize speech."""

    def __init__(
        self,
        agent: object,
        *,
        profile: str,
        locks: object | None = None,
        confirm_tools: bool = False,
        autonomous: bool = False,
    ) -> None:
        self._agent = agent
        self._profile = profile
        self._locks = locks
        self.confirm_tools = confirm_tools
        self.autonomous = autonomous
        self.forced_mode = ""

    async def transcribe(self, pcm: bytes, sample_rate: int) -> str:
        pcm16 = resample_pcm(pcm, sample_rate, 16000)
        wav = pcm_to_wav(pcm16, 16000)
        fd, path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        try:
            Path(path).write_bytes(wav)
            # Whisper's native libraries must not load in the gateway process.
            return await _transcribe_subprocess(path)
        finally:
            try:
                os.remove(path)
            except OSError:
                logger.debug("Could not remove voice wav %s", path, exc_info=True)

    async def reply(
        self,
        text: str,
        conversation_id: str,
        cancel: asyncio.Event,
        *,
        run_agent: str = "",
    ) -> AsyncIterator[str | VoiceNote | VoiceCue]:
        from core.runtime.executor import run_holix
        from core.voice.intent import explicit_voice_mode

        # «Переключись в режим действий» overrides a pinned chat for this turn and after.
        pin = explicit_voice_mode(text)
        forced = str(getattr(self, "forced_mode", "") or "").strip().lower()
        if pin in {"chat", "react"}:
            self.forced_mode = pin
            mode = pin
        elif forced in {"chat", "react", "plan_and_execute", "hybrid"}:
            mode = forced
        else:
            # Auto in a live call is a conversation. Actions still take the tool loop.
            from core.voice.intent import voice_execution_mode

            mode = await voice_execution_mode(self._agent, text, conversation_id)
            if mode not in {"chat", "react", "plan_and_execute", "hybrid"}:
                mode = "chat"
        pinned = bool(pin)
        spoken = (_SPOKEN if mode == "chat" else _SPOKEN_ACTION) + text
        custom = _custom_agent(self._profile, run_agent, self._agent)

        async def stream() -> AsyncIterator[str | VoiceNote | VoiceCue]:
            from core.security.confirmation import (
                autonomous_scope,
                reset_autonomous,
                reset_voice_tool_confirm,
                voice_tool_confirm_scope,
            )
            from core.tools import execution_context as ec
            from core.tools.execution_context import (
                _interaction_bridge,
                cancel_scope,
                reset_cancel_scope,
            )

            token = voice_tool_confirm_scope(True) if self.confirm_tools else None
            auto_token = autonomous_scope(True) if self.autonomous else None
            cancel_token = cancel_scope(cancel)
            bridge = getattr(getattr(self._agent, "subagents", None), "interactions", None)
            bridge_token = _interaction_bridge.set(bridge) if bridge is not None else None
            persona_token = mcp_token = skill_token = None
            if custom is not None:
                # Same inherit rules as sync_custom_type_profile_bindings: an
                # empty selection with *_inherit means "use the profile set".
                persona = (custom.system_prompt or "").strip()
                if persona:
                    persona_token = ec.agent_persona_scope(persona)
                if custom.mcp_servers or not custom.mcp_inherit:
                    # The dialogue run uses the main slot; key the allowlist there.
                    mcp_token = ec.mcp_assignments_scope({"main": list(custom.mcp_servers)})
                if custom.skills or not custom.skills_inherit:
                    skill_token = ec.skill_allowlist_scope(set(custom.skills))
            try:
                async for piece in self._read_reply(
                    run_holix, spoken, conversation_id, mode, cancel, pin=pinned
                ):
                    yield piece
            finally:
                if skill_token is not None:
                    ec.reset_skill_allowlist_scope(skill_token)
                if mcp_token is not None:
                    ec.reset_mcp_assignments_scope(mcp_token)
                if persona_token is not None:
                    ec.reset_agent_persona_scope(persona_token)
                if bridge_token is not None:
                    _interaction_bridge.reset(bridge_token)
                reset_cancel_scope(cancel_token)
                if auto_token is not None:
                    reset_autonomous(auto_token)
                if token is not None:
                    reset_voice_tool_confirm(token)

        # Each desktop chat has its own voice session. The process-wide request
        # lock would make every other chat wait until this reply finished.
        async for piece in stream():
            yield piece

    async def _read_reply(
        self,
        run_holix: object,
        spoken: str,
        conversation_id: str,
        mode: str,
        cancel: asyncio.Event,
        pin: bool = False,
    ) -> AsyncIterator[str | VoiceNote | VoiceCue]:
        yielded = False
        yield VoiceCue(kind="mode_pin" if pin else "mode", value=mode)
        async for event in run_holix(  # type: ignore[operator]
            self._agent,
            spoken,
            conversation_id,
            stream=True,
            execution_mode=mode,
        ):
            if cancel.is_set():
                return
            note = _trace_note(event)
            if note:
                yield VoiceNote(note)
            cue = _tool_cue(event)
            if cue is not None:
                yield cue
            if isinstance(event, AssistantDeltaEvent) and event.content:
                yielded = True
                yield event.content
            elif isinstance(event, FinalResponseEvent):
                if not yielded and event.content:
                    yield event.content
                return
            elif isinstance(event, ErrorEvent):
                return

    async def synthesize(
        self,
        text: str,
        sample_rate: int,
        cancel: asyncio.Event,
    ) -> AsyncIterator[bytes]:
        from core.voice.speech import plain_speech

        # Последний рубеж: эмодзи и «...» не должны дойти до TTS ни от кого.
        spoken = plain_speech(text)
        if cancel.is_set() or not spoken:
            return
        from core.voice.profile_settings import dialogue_settings

        blob = await _fetch_tts(spoken, voice=str(dialogue_settings(self._profile)["voice"]))
        if cancel.is_set() or not blob:
            return
        from config import settings

        pcm, rate = wav_to_pcm(blob, default_rate=settings.voice_tts_sample_rate)
        if not pcm:
            return
        yield resample_pcm(pcm, rate, sample_rate)


def _tool_text(value: object, limit: int = 8000) -> str:
    """Keep newlines so a diff or a file body can be opened in the chat."""
    if isinstance(value, str):
        text = value
    else:
        import json

        text = json.dumps(value, ensure_ascii=False, indent=2)
    text = text.replace("\r\n", "\n").strip()
    if len(text) > limit:
        text = text[:limit] + "\n…"
    return text


def _tool_arguments(arguments: object) -> str:
    if not isinstance(arguments, dict):
        return ""
    parts: list[str] = []
    for key, value in list(arguments.items())[:12]:
        text = _tool_text(value, 6000)
        if not text:
            continue
        parts.append(f"{key}:\n{text}" if "\n" in text else f"{key}: {text}")
    return "\n".join(parts)


def _tool_cue(event: object) -> VoiceCue | None:
    """Tell the page when a tool is actually running, with the body to expand."""
    if isinstance(event, ToolCallStartEvent):
        name = (event.tool_name or "tool").strip() or "tool"
        return VoiceCue(
            kind="tool", value="run", name=name, detail=_tool_arguments(event.arguments)
        )
    if isinstance(event, ToolCallResultEvent):
        name = (event.tool_name or "").strip() or "tool"
        return VoiceCue(kind="tool", value="done", name=name, detail=_tool_text(event.result))
    if isinstance(event, ToolCallErrorEvent):
        name = (event.tool_name or "tool").strip() or "tool"
        return VoiceCue(kind="tool", value="error", name=name, detail=_tool_text(event.error, 2000))
    return None


def _trace_note(event: object) -> str:
    """Short status line for the voice page. Tool dumps stay off the call."""
    if isinstance(event, ThinkingEvent):
        return (event.message or "").strip()
    if isinstance(event, ToolCallStartEvent):
        name = (event.tool_name or "tool").strip() or "tool"
        return f"Инструмент: {name}"
    if isinstance(event, ToolCallErrorEvent):
        name = (event.tool_name or "tool").strip() or "tool"
        detail = (event.error or "").strip().splitlines()
        tail = detail[0][:120] if detail else ""
        return f"Ошибка {name}: {tail}".strip()
    if isinstance(event, ErrorEvent):
        return (event.error or "").strip()
    return ""


def _tts_url(base: str) -> str:
    url = base.strip().rstrip("/")
    if url.endswith("/audio/speech"):
        return url
    if url.endswith("/v1"):
        return url + "/audio/speech"
    return url + "/v1/audio/speech"


async def _transcribe_subprocess(path: str) -> str:
    """Run speech recognition in another interpreter and return its stdout."""
    import sys

    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "integrations.telegram.stt_proc",
        path,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=os.environ.copy(),
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=120)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        raise RuntimeError("Speech recognition timed out") from None
    if proc.returncode != 0:
        detail = stderr.decode("utf-8", errors="replace").strip()
        logger.warning("speech process failed: %s", detail[:300])
        raise RuntimeError(detail.splitlines()[-1] if detail else "Speech recognition failed")
    return stdout.decode("utf-8", errors="replace").strip()


def say_voice_for(text: str) -> str | None:
    """macOS voice. Russian text uses Milena. ``HOLIX_TTS_SAY_VOICE`` overrides."""
    chosen = os.environ.get("HOLIX_TTS_SAY_VOICE", "").strip()
    if chosen:
        return chosen
    if any("а" <= ch.lower() <= "я" or ch.lower() == "ё" for ch in text):
        return "Milena"
    return None


async def _say_wav(text: str) -> bytes:
    """Render speech with macOS ``say``. Empty when the command is missing."""
    import shutil

    if not shutil.which("say"):
        return b""
    voice = say_voice_for(text)
    fd, path = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    command = ["say", "-o", path, "--file-format=WAVE", "--data-format=LEI16@16000"]
    if voice:
        command[1:1] = ["-v", voice]
    try:
        proc = await asyncio.create_subprocess_exec(
            *command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        _stdout, stderr = await proc.communicate(text.encode("utf-8"))
        if proc.returncode != 0:
            logger.warning("say failed: %s", stderr[:200])
            return b""
        return Path(path).read_bytes()
    finally:
        try:
            os.remove(path)
        except OSError:
            logger.debug("Could not remove say wav %s", path, exc_info=True)


async def _fetch_tts(text: str, *, voice: str = "") -> bytes:
    """HTTP TTS when configured, otherwise macOS ``say`` so the caller can hear the reply."""
    from config import settings
    from core.voice.profile_settings import normalize_voice

    chosen = normalize_voice(voice) or normalize_voice(settings.voice_tts_voice) or "xenia"
    base = (settings.voice_tts_base_url or "").strip()
    if not base:
        return await _say_wav(text)
    import aiohttp

    headers = {"Content-Type": "application/json"}
    key = (settings.voice_tts_api_key or "").strip()
    if key:
        headers["Authorization"] = f"Bearer {key}"
    payload = {
        "model": settings.voice_tts_model or "tts-1",
        "voice": chosen,
        "input": text,
        "response_format": "pcm",
    }
    timeout = aiohttp.ClientTimeout(total=30)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(_tts_url(base), json=payload, headers=headers) as resp:
                body = await resp.read()
                if resp.status != 200 or not body:
                    logger.warning("TTS HTTP %s: %s", resp.status, body[:200])
                    return await _say_wav(text)
                return body
    except Exception:
        logger.warning("TTS request failed", exc_info=True)
        return await _say_wav(text)
