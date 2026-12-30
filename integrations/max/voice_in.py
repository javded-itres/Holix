"""Turn a MAX voice note into text so the reply can be spoken back."""

from __future__ import annotations

import tempfile
from pathlib import Path

from integrations.max.client import MaxClient
from integrations.max.file_handler import PendingMaxAttachment, download_max_attachment


def only_audio(items: list[PendingMaxAttachment]) -> bool:
    """True when every attachment is a voice or audio clip."""
    return bool(items) and all(item.attachment_type == "audio" for item in items)


async def transcribe_max_audio(
    client: MaxClient,
    items: list[PendingMaxAttachment],
    *,
    profile: str,
) -> str:
    """Download each clip and return the joined transcript."""
    from integrations.telegram.voice_handler import (
        VoiceTranscriber,
        resolve_whisper_config,
        suffix_for_audio,
    )

    transcriber = VoiceTranscriber(resolve_whisper_config(profile=profile))
    parts: list[str] = []
    for item in items:
        suffix = suffix_for_audio(mime_type=item.mime_type, file_path=item.file_name)
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as handle:
            dest = Path(handle.name)
        try:
            await download_max_attachment(client, item, dest)
            text = await transcriber.transcribe(str(dest), suffix=suffix)
        finally:
            dest.unlink(missing_ok=True)
        spoken = (text or "").strip()
        if spoken:
            parts.append(spoken)
    return "\n".join(parts)
