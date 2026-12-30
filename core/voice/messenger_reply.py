"""Turn a messenger reply into one voice note.

The live dialogue already speaks through the same TTS server. Telegram and
MAX need a file: Ogg Opus when the server or ffmpeg can make one, otherwise
the WAV from macOS ``say``.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil

logger = logging.getLogger(__name__)

_SPEECH_LIMIT = 3500
_FENCE = re.compile(r"```.*?```", re.DOTALL)
_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_CODE = re.compile(r"`([^`]*)`")
_MARK = re.compile(r"[#>*_~]+")
_MEDIA = re.compile(r"\[\[holix-media:[^\]]*\]\]")
_SPACE = re.compile(r"\s+")
_BEFORE_PUNCT = re.compile(r"\s+([.,!?;:])")
_ON = {"1", "true", "yes", "on"}
_OFF = {"0", "false", "no", "off"}


def spoken_text(raw: str) -> str:
    """Plain sentence for the speaker. Markup and code fences stay out."""
    text = _FENCE.sub(" ", raw or "")
    text = _MEDIA.sub(" ", text)
    text = _IMAGE.sub(" ", text)
    text = _LINK.sub(r"\1", text)
    text = _CODE.sub(r"\1", text)
    text = _MARK.sub(" ", text)
    text = _SPACE.sub(" ", text)
    text = _BEFORE_PUNCT.sub(r"\1", text).strip()
    if len(text) <= _SPEECH_LIMIT:
        return text
    cut = text[:_SPEECH_LIMIT].rsplit(" ", 1)[0].strip()
    return cut or text[:_SPEECH_LIMIT].strip()


def voice_replies_enabled(profile: str) -> bool:
    """Profile switch for Telegram and MAX voice replies.

    ``HOLIX_MESSENGER_VOICE_REPLIES`` forces the switch on or off.
    """
    raw = os.environ.get("HOLIX_MESSENGER_VOICE_REPLIES", "").strip().lower()
    if raw in _ON:
        return True
    if raw in _OFF:
        return False
    try:
        from core.voice.profile_settings import dialogue_settings

        return bool(dialogue_settings(profile or "default").get("voice_replies"))
    except Exception:
        logger.debug("voice reply setting unreadable", exc_info=True)
        return False


async def synthesize_for_profile(profile: str, text: str) -> tuple[bytes, str, str] | None:
    """Audio bytes, filename, and mime for this profile's saved voice."""
    voice = ""
    try:
        from core.voice.profile_settings import dialogue_settings

        voice = str(dialogue_settings(profile or "default").get("voice") or "")
    except Exception:
        logger.debug("dialogue voice unreadable", exc_info=True)
    return await synthesize_voice_note(text, voice=voice)


async def synthesize_voice_note(text: str, *, voice: str = "") -> tuple[bytes, str, str] | None:
    """One voice file, or nothing when there is no speech to render."""
    spoken = spoken_text(text)
    if not spoken:
        return None
    from config import settings
    from core.voice.profile_settings import normalize_voice

    chosen = normalize_voice(voice) or normalize_voice(settings.voice_tts_voice) or "xenia"
    base = (settings.voice_tts_base_url or "").strip()
    if base:
        ogg = await _fetch_opus(spoken, chosen)
        if ogg.startswith(b"OggS"):
            return ogg, "reply.ogg", "audio/ogg"
    from core.voice.hooks import _say_wav

    wav = await _say_wav(spoken)
    if not wav:
        return None
    ogg = await _wav_to_ogg(wav)
    if ogg.startswith(b"OggS"):
        return ogg, "reply.ogg", "audio/ogg"
    return wav, "reply.wav", "audio/wav"


async def _fetch_opus(text: str, voice: str) -> bytes:
    import aiohttp

    from config import settings
    from core.voice.hooks import _tts_url

    headers = {"Content-Type": "application/json"}
    key = (settings.voice_tts_api_key or "").strip()
    if key:
        headers["Authorization"] = f"Bearer {key}"
    payload = {
        "model": settings.voice_tts_model or "tts-1",
        "voice": voice,
        "input": text,
        "response_format": "opus",
    }
    timeout = aiohttp.ClientTimeout(total=45)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(
                _tts_url(settings.voice_tts_base_url), json=payload, headers=headers
            ) as resp:
                body = await resp.read()
                if resp.status != 200 or not body:
                    logger.warning("messenger TTS HTTP %s", resp.status)
                    return b""
                return body
    except Exception:
        logger.warning("messenger TTS request failed", exc_info=True)
        return b""


async def _wav_to_ogg(wav: bytes) -> bytes:
    if not wav or shutil.which("ffmpeg") is None:
        return b""
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        "pipe:0",
        "-c:a",
        "libopus",
        "-b:a",
        "32k",
        "-f",
        "ogg",
        "pipe:1",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, err = await proc.communicate(wav)
    if proc.returncode != 0 or not out.startswith(b"OggS"):
        logger.warning("ffmpeg voice encode failed: %s", (err or b"")[:200])
        return b""
    return out
