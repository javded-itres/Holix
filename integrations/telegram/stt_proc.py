"""Speech-to-text in a separate interpreter.

The gateway process already runs Chroma's native threads. Loading
faster-whisper there pulls in CTranslate2 and onnxruntime, and Chroma
then segfaults as soon as the caller speaks. This module is started
with ``python -m integrations.telegram.stt_proc WAV`` so those libraries
stay out of the gateway.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    """Transcribe one audio file and write the text to stdout."""
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print("usage: python -m integrations.telegram.stt_proc WAV", file=sys.stderr)
        return 2
    os.environ["HOLIX_COMPANION_PROCESS"] = "1"
    path = args[0]
    from integrations.telegram.voice_handler import VoiceTranscriber, resolve_whisper_config

    profile = (os.environ.get("HOLIX_PROFILE") or "default").strip() or "default"
    config = resolve_whisper_config(profile=profile)
    suffix = Path(path).suffix or ".wav"
    text = asyncio.run(VoiceTranscriber(config).transcribe(path, suffix=suffix))
    sys.stdout.write(text.strip())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
