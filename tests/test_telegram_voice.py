"""Telegram voice transcription helpers."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from integrations.telegram.voice_handler import (
    VoiceTranscriber,
    WhisperConfig,
    format_transcription_preview,
    local_whisper_download_root,
    process_voice_message,
    resolve_whisper_config,
    suffix_for_audio,
    warm_local_whisper_model,
)


def test_suffix_for_audio() -> None:
    assert suffix_for_audio(mime_type="audio/ogg") == ".ogg"
    assert suffix_for_audio(mime_type="audio/mpeg") == ".mp3"
    assert suffix_for_audio(file_path="voices/note.M4A") == ".m4a"
    assert suffix_for_audio() == ".ogg"


def test_format_transcription_preview_escapes_html() -> None:
    text = 'Say <b>hello</b> & "test"'
    out = format_transcription_preview(text)
    assert "<b>" not in out
    assert "&amp;" in out


def test_resolve_whisper_config_requires_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("LITELLM_API_KEY", raising=False)
    from config import settings

    monkeypatch.setattr(settings, "openai_api_key", "")
    monkeypatch.setattr(settings, "whisper_api_key", "")
    monkeypatch.setattr(settings, "whisper_base_url", "")
    monkeypatch.setattr(settings, "whisper_use_profile_litellm", False)
    monkeypatch.setattr(settings, "whisper_backend", "api")
    monkeypatch.setattr(
        "integrations.telegram.voice_handler.faster_whisper_available",
        lambda: False,
    )
    with pytest.raises(RuntimeError, match="Whisper not configured"):
        resolve_whisper_config()


def test_resolve_whisper_config_local(monkeypatch: pytest.MonkeyPatch) -> None:
    from config import settings

    monkeypatch.setattr(settings, "whisper_backend", "local")
    monkeypatch.setattr(settings, "whisper_local_model", "small")
    monkeypatch.setattr(settings, "whisper_local_device", "cpu")
    monkeypatch.setattr(settings, "whisper_local_compute_type", "int8")
    monkeypatch.setattr(settings, "telegram_voice_language", "ru")
    monkeypatch.setattr(
        "integrations.telegram.voice_handler.faster_whisper_available",
        lambda: True,
    )

    cfg = resolve_whisper_config()
    assert cfg.backend == "local"
    assert cfg.model == "small"
    assert cfg.language == "ru"
    assert cfg.api_key == ""


def test_local_whisper_download_root_default(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    from config import settings

    monkeypatch.setattr(settings, "whisper_local_download_root", "")
    monkeypatch.setattr(
        "integrations.telegram.voice_handler.resolve_holix_home",
        lambda: tmp_path / "holix",
    )

    root = local_whisper_download_root()
    assert root == str(tmp_path / "holix" / "models" / "whisper")
    assert (tmp_path / "holix" / "models" / "whisper").is_dir()


def test_warm_local_whisper_model_downloads_when_local(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from config import settings

    monkeypatch.setattr(settings, "whisper_auto_download", True)
    monkeypatch.setattr(settings, "telegram_voice_enabled", True)
    monkeypatch.setattr(settings, "whisper_backend", "local")
    monkeypatch.setattr(settings, "whisper_local_model", "tiny")
    monkeypatch.setattr(
        "integrations.telegram.voice_handler.faster_whisper_available",
        lambda: True,
    )

    called: list[str] = []

    def fake_get_local_model(config: WhisperConfig) -> object:
        called.append(config.model)
        return object()

    monkeypatch.setattr(
        "integrations.telegram.voice_handler._get_local_model",
        fake_get_local_model,
    )

    assert warm_local_whisper_model() is True
    assert called == ["tiny"]


def test_warm_local_whisper_model_skips_api_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    from config import settings

    monkeypatch.setattr(settings, "whisper_auto_download", True)
    monkeypatch.setattr(settings, "telegram_voice_enabled", True)
    monkeypatch.setattr(settings, "whisper_backend", "api")
    monkeypatch.setattr(settings, "openai_api_key", "sk-test")
    monkeypatch.setattr(
        "integrations.telegram.voice_handler.faster_whisper_available",
        lambda: True,
    )

    def _fail(_config: WhisperConfig) -> object:
        raise AssertionError("should not load local model")

    monkeypatch.setattr("integrations.telegram.voice_handler._get_local_model", _fail)

    assert warm_local_whisper_model() is False


def test_resolve_whisper_config_local_requires_package(monkeypatch: pytest.MonkeyPatch) -> None:
    from config import settings

    monkeypatch.setattr(settings, "whisper_backend", "local")
    monkeypatch.setattr(
        "integrations.telegram.voice_handler.faster_whisper_available",
        lambda: False,
    )
    with pytest.raises(RuntimeError, match="faster-whisper"):
        resolve_whisper_config()


def test_resolve_prefers_local_whisper_over_the_chat_hub(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from config import settings

    monkeypatch.setenv("HOLIX_HOME", str(tmp_path))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("LITELLM_API_KEY", raising=False)
    monkeypatch.setattr(settings, "whisper_backend", "api")
    monkeypatch.setattr(settings, "openai_api_key", "")
    monkeypatch.setattr(settings, "whisper_api_key", "")
    monkeypatch.setattr(settings, "whisper_base_url", "")
    monkeypatch.setattr(settings, "whisper_use_profile_litellm", True)
    monkeypatch.setattr(settings, "whisper_local_model", "base")
    monkeypatch.setattr(
        "integrations.telegram.voice_handler.faster_whisper_available",
        lambda: True,
    )
    monkeypatch.setattr(
        "integrations.telegram.voice_handler._profile_litellm_credentials",
        lambda profile: ("sk-hub", "https://hub.example"),
    )

    cfg = resolve_whisper_config(profile="p")
    assert cfg.backend == "local"
    assert cfg.model == "base"
    assert cfg.api_key == ""


def test_saved_audio_model_uses_the_chat_hub(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from integrations.telegram.recognition_settings import save_recognition

    from config import settings

    monkeypatch.setenv("HOLIX_HOME", str(tmp_path))
    save_recognition(image_model="glm-5.3-flash", audio_model="whisper-lab")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("LITELLM_API_KEY", raising=False)
    monkeypatch.setattr(settings, "whisper_backend", "api")
    monkeypatch.setattr(settings, "openai_api_key", "")
    monkeypatch.setattr(settings, "whisper_api_key", "")
    monkeypatch.setattr(settings, "whisper_base_url", "")
    monkeypatch.setattr(
        "integrations.telegram.voice_handler.faster_whisper_available",
        lambda: True,
    )
    monkeypatch.setattr(
        "integrations.telegram.voice_handler._profile_litellm_credentials",
        lambda profile: ("sk-hub", "https://hub.example"),
    )

    cfg = resolve_whisper_config(profile="p")
    assert cfg.backend == "litellm"
    assert cfg.model == "whisper-lab"
    assert cfg.api_key == "sk-hub"
    assert cfg.base_url == "https://hub.example"


def test_explicit_whisper_env_beats_the_saved_audio_model(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from integrations.telegram.recognition_settings import save_recognition

    from config import settings

    monkeypatch.setenv("HOLIX_HOME", str(tmp_path))
    save_recognition(image_model="glm-5.3-flash", audio_model="whisper-lab")
    monkeypatch.setattr(settings, "whisper_backend", "api")
    monkeypatch.setattr(settings, "whisper_api_key", "sk-litellm")
    monkeypatch.setattr(settings, "whisper_base_url", "http://192.168.1.1:4000/v1")
    monkeypatch.setattr(settings, "whisper_model", "whisper")
    monkeypatch.setattr(settings, "telegram_voice_language", "")

    cfg = resolve_whisper_config(profile="p")
    assert cfg.model == "whisper"
    assert cfg.api_key == "sk-litellm"


def test_local_snapshot_ready_sees_a_real_weight(tmp_path) -> None:
    from integrations.telegram.voice_handler import _local_snapshot_ready

    snap = tmp_path / "models--Systran--faster-whisper-base" / "snapshots" / "rev"
    snap.mkdir(parents=True)
    (snap / "model.bin").write_bytes(b"x" * 1_000_001)
    assert _local_snapshot_ready(str(tmp_path), "base") is True
    assert _local_snapshot_ready(str(tmp_path), "small") is False


def test_resolve_whisper_config_litellm_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    from config import settings

    monkeypatch.setattr(settings, "whisper_backend", "api")
    monkeypatch.setattr(settings, "whisper_api_key", "sk-litellm")
    monkeypatch.setattr(settings, "whisper_base_url", "http://192.168.1.1:4000/v1")
    monkeypatch.setattr(settings, "whisper_model", "whisper")
    monkeypatch.setattr(settings, "telegram_voice_language", "")

    cfg = resolve_whisper_config()
    assert cfg.api_key == "sk-litellm"
    assert cfg.base_url == "http://192.168.1.1:4000"
    assert cfg.model == "whisper"
    assert cfg.backend == "litellm"


def test_resolve_whisper_config_from_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    from config import settings

    monkeypatch.setattr(settings, "whisper_backend", "api")
    monkeypatch.setattr(settings, "openai_api_key", "sk-test")
    monkeypatch.setattr(settings, "openai_base_url", "https://api.openai.com/v1")
    monkeypatch.setattr(settings, "whisper_model", "whisper-1")
    monkeypatch.setattr(settings, "telegram_voice_language", "ru")

    cfg = resolve_whisper_config()
    assert cfg.api_key == "sk-test"
    assert cfg.base_url == "https://api.openai.com"
    assert cfg.model == "whisper-1"
    assert cfg.language == "ru"


@pytest.mark.asyncio
async def test_voice_transcriber_local_backend(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    audio = tmp_path / "voice.ogg"
    audio.write_bytes(b"fake-audio")

    class FakeSegment:
        def __init__(self, text: str) -> None:
            self.text = text

    def fake_transcribe_sync(path: str, config: WhisperConfig) -> str:
        assert path == str(audio)
        assert config.backend == "local"
        return "локальный текст"

    monkeypatch.setattr(
        "integrations.telegram.voice_handler._transcribe_local_sync",
        fake_transcribe_sync,
    )

    cfg = WhisperConfig(
        api_key="",
        base_url="",
        model="base",
        backend="local",
    )
    transcriber = VoiceTranscriber(cfg)
    result = await transcriber.transcribe(str(audio), suffix=".ogg")
    assert result == "локальный текст"


@pytest.mark.asyncio
async def test_voice_transcriber_success(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    audio = tmp_path / "voice.ogg"
    audio.write_bytes(b"fake-audio")

    class FakeResponse:
        status = 200

        async def text(self) -> str:
            return json.dumps({"text": "Привет мир"})

    response = FakeResponse()

    class PostCtx:
        async def __aenter__(self):
            return response

        async def __aexit__(self, *args):
            return None

    session = MagicMock()
    session.post.return_value = PostCtx()

    class SessionCtx:
        async def __aenter__(self):
            return session

        async def __aexit__(self, *args):
            return None

    monkeypatch.setattr(
        "integrations.telegram.voice_handler.aiohttp.ClientSession",
        lambda *a, **k: SessionCtx(),
    )

    cfg = WhisperConfig(api_key="sk-test", base_url="https://api.openai.com", model="whisper-1")
    transcriber = VoiceTranscriber(cfg)
    result = await transcriber.transcribe(str(audio), suffix=".ogg")
    assert result == "Привет мир"


def _session_with_status(status: int, body: str):
    class FakeResponse:
        def __init__(self) -> None:
            self.status = status

        async def text(self) -> str:
            return body

    response = FakeResponse()

    class PostCtx:
        async def __aenter__(self):
            return response

        async def __aexit__(self, *args):
            return None

    session = MagicMock()
    session.post.return_value = PostCtx()

    class SessionCtx:
        async def __aenter__(self):
            return session

        async def __aexit__(self, *args):
            return None

    return SessionCtx


@pytest.mark.asyncio
async def test_voice_transcriber_falls_back_when_hub_rejects_audio(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    audio = tmp_path / "voice.ogg"
    audio.write_bytes(b"fake-audio")
    monkeypatch.setattr(
        "integrations.telegram.voice_handler.aiohttp.ClientSession",
        lambda *a, **k: _session_with_status(405, "Method Not Allowed")(),
    )
    monkeypatch.setattr(
        "integrations.telegram.voice_handler.faster_whisper_available",
        lambda: True,
    )

    def fake_local(path: str, config: WhisperConfig) -> str:
        assert path == str(audio)
        assert config.backend == "local"
        assert config.model
        return "локально"

    monkeypatch.setattr(
        "integrations.telegram.voice_handler._transcribe_local_sync",
        fake_local,
    )
    cfg = WhisperConfig(
        api_key="sk-test",
        base_url="https://hub.example",
        model="whisper-1",
        backend="litellm",
    )
    text = await VoiceTranscriber(cfg).transcribe(str(audio), suffix=".ogg")
    assert text == "локально"


@pytest.mark.asyncio
async def test_voice_transcriber_falls_back_when_hub_will_not_proxy_speech(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    audio = tmp_path / "voice.wav"
    audio.write_bytes(b"fake-audio")
    body = (
        '{"error":{"message":"голос через hub не проксируется. '
        'Подключите локальный бэкенд (тип vLLM) с URL сервера речи."}}'
    )
    monkeypatch.setattr(
        "integrations.telegram.voice_handler.aiohttp.ClientSession",
        lambda *a, **k: _session_with_status(400, body)(),
    )
    monkeypatch.setattr(
        "integrations.telegram.voice_handler.faster_whisper_available",
        lambda: True,
    )

    def fake_local(path: str, config: WhisperConfig) -> str:
        assert path == str(audio)
        assert config.backend == "local"
        return "локально"

    monkeypatch.setattr(
        "integrations.telegram.voice_handler._transcribe_local_sync",
        fake_local,
    )
    cfg = WhisperConfig(
        api_key="sk-test",
        base_url="https://hub.mikrollm.ru",
        model="gigaam-v3-e2e-rnnt",
        backend="litellm",
    )
    text = await VoiceTranscriber(cfg).transcribe(str(audio), suffix=".wav")
    assert text == "локально"


@pytest.mark.asyncio
async def test_voice_transcriber_keeps_api_errors(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    audio = tmp_path / "voice.ogg"
    audio.write_bytes(b"fake-audio")
    monkeypatch.setattr(
        "integrations.telegram.voice_handler.aiohttp.ClientSession",
        lambda *a, **k: _session_with_status(500, "upstream failed")(),
    )
    monkeypatch.setattr(
        "integrations.telegram.voice_handler.faster_whisper_available",
        lambda: True,
    )
    monkeypatch.setattr(
        "integrations.telegram.voice_handler._transcribe_local_sync",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("no local fallback")),
    )
    cfg = WhisperConfig(
        api_key="sk-test",
        base_url="https://hub.example",
        model="whisper-1",
        backend="litellm",
    )
    with pytest.raises(RuntimeError, match="Whisper API error 500"):
        await VoiceTranscriber(cfg).transcribe(str(audio), suffix=".ogg")


def test_local_whisper_skips_cpus_without_avx2(monkeypatch: pytest.MonkeyPatch) -> None:
    import builtins

    from integrations.telegram.voice_handler import faster_whisper_available

    monkeypatch.setattr(
        "integrations.telegram.voice_handler._cpu_can_run_local_whisper",
        lambda: False,
    )
    real_import = builtins.__import__

    def guard(name: str, *args, **kwargs):
        if name == "faster_whisper":
            raise AssertionError("faster-whisper must not be imported")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guard)
    assert faster_whisper_available() is False


@pytest.mark.asyncio
async def test_process_voice_message_cleans_temp_file(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    audio = tmp_path / "voice.ogg"
    audio.write_bytes(b"fake-audio")

    bot = AsyncMock()
    bot.get_file.return_value = MagicMock(file_path="voice/file.ogg")

    async def _download(src, destination: str) -> None:
        with open(destination, "wb") as fh:
            fh.write(b"fake")

    bot.download_file = AsyncMock(side_effect=_download)

    cfg = WhisperConfig(api_key="sk-test", base_url="https://api.openai.com", model="whisper-1")

    async def fake_transcribe(self, audio_path: str, *, suffix: str = ".ogg") -> str:
        assert audio_path.endswith(".ogg")
        return "ok"

    monkeypatch.setattr(VoiceTranscriber, "transcribe", fake_transcribe)

    text = await process_voice_message(bot, "file-id", config=cfg)
    assert text == "ok"
