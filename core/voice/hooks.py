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
    ) -> None:
        self._agent = agent
        self._profile = profile
        self._locks = locks
        self.confirm_tools = confirm_tools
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
    ) -> AsyncIterator[str | VoiceNote | VoiceCue]:
        from core.runtime.executor import run_holix

        forced = str(getattr(self, "forced_mode", "") or "").strip().lower()
        if forced in {"chat", "react", "plan_and_execute", "hybrid"}:
            mode = forced
        else:
            # Auto is Telegram's default: the full tool loop, not a tool-less chat.
            mode = "react"
        spoken = (_SPOKEN if mode == "chat" else _SPOKEN_ACTION) + text

        async def stream() -> AsyncIterator[str | VoiceNote | VoiceCue]:
            from core.security.confirmation import (
                reset_voice_tool_confirm,
                voice_tool_confirm_scope,
            )
            from core.tools.execution_context import cancel_scope, reset_cancel_scope

            token = voice_tool_confirm_scope(True) if self.confirm_tools else None
            cancel_token = cancel_scope(cancel)
            try:
                async for piece in self._read_reply(
                    run_holix, spoken, conversation_id, mode, cancel
                ):
                    yield piece
            finally:
                reset_cancel_scope(cancel_token)
                if token is not None:
                    reset_voice_tool_confirm(token)

        lock = getattr(self._locks, "agent_request", None)
        if lock is None:
            async for piece in stream():
                yield piece
            return
        async with lock:
            async for piece in stream():
                yield piece

    async def _read_reply(
        self,
        run_holix: object,
        spoken: str,
        conversation_id: str,
        mode: str,
        cancel: asyncio.Event,
    ) -> AsyncIterator[str | VoiceNote | VoiceCue]:
        yielded = False
        yield VoiceCue(kind="mode", value=mode)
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
        if cancel.is_set() or not text.strip():
            return
        from core.voice.profile_settings import dialogue_settings

        blob = await _fetch_tts(text, voice=str(dialogue_settings(self._profile)["voice"]))
        if cancel.is_set() or not blob:
            return
        from config import settings

        pcm, rate = wav_to_pcm(blob, default_rate=settings.voice_tts_sample_rate)
        if not pcm:
            return
        yield resample_pcm(pcm, rate, sample_rate)


def _tool_cue(event: object) -> VoiceCue | None:
    """Tell the page when a tool is actually running."""
    if isinstance(event, ToolCallStartEvent):
        name = (event.tool_name or "tool").strip() or "tool"
        return VoiceCue(kind="tool", value="run", name=name)
    if isinstance(event, (ToolCallResultEvent, ToolCallErrorEvent)):
        name = (event.tool_name or "").strip()
        return VoiceCue(kind="tool", value="done", name=name)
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
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(_tts_url(base), json=payload, headers=headers) as resp:
            body = await resp.read()
            if resp.status != 200:
                logger.warning("TTS HTTP %s: %s", resp.status, body[:200])
                return b""
            return body
