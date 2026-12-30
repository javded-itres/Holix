"""Send one synthesized voice note through the live Telegram or MAX bot."""

from __future__ import annotations

import logging
import os
import tempfile
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


async def send_telegram_voice(bot: Any, chat_id: int, text: str, *, profile: str) -> bool:
    """Send a voice note. The text reply is a separate message."""
    from aiogram.types import BufferedInputFile
    from core.voice.messenger_reply import synthesize_for_profile

    note = await synthesize_for_profile(profile, text)
    if note is None:
        return False
    data, filename, _mime = note
    payload = BufferedInputFile(data, filename=filename)
    if filename.endswith(".ogg"):
        await bot.send_voice(chat_id, payload)
    else:
        await bot.send_audio(chat_id, payload)
    return True


async def send_max_voice(
    client: Any,
    text: str,
    *,
    profile: str,
    user_id: int | None = None,
    chat_id: int | None = None,
) -> bool:
    """Upload the note as audio, then the caller sends the text."""
    from core.voice.messenger_reply import synthesize_for_profile

    from integrations.max.uploads import send_file_message

    note = await synthesize_for_profile(profile, text)
    if note is None:
        return False
    data, filename, _mime = note
    suffix = Path(filename).suffix or ".ogg"
    fd, raw_path = tempfile.mkstemp(suffix=suffix)
    os.close(fd)
    path = Path(raw_path)
    try:
        path.write_bytes(data)
        await send_file_message(
            client,
            path,
            user_id=user_id,
            chat_id=chat_id,
            caption="",
            upload_type="audio",
            hide_filename=True,
        )
    finally:
        try:
            path.unlink()
        except OSError:
            logger.debug("could not remove voice file %s", path, exc_info=True)
    return True
