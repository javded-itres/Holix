"""One saved voice accepts the caller. Another voice does not start a turn."""

from __future__ import annotations

import asyncio
import math

import numpy as np
import pytest
from core.voice.live import LiveVoiceSession
from core.voice.speaker import SpeakerLock, same_voice, voice_vector

from tests.test_voice_live import ScriptHooks, _silence, _tone, _voice


def _vowel(f0: float, formant: float, *, seconds: float = 1.2, rate: int = 16000) -> bytes:
    count = int(rate * seconds)
    period = max(1, int(rate / f0))
    excitation = np.zeros(count, dtype=np.float64)
    excitation[::period] = 1.0
    radius = 0.97
    omega = 2.0 * math.pi * formant / rate
    first = 2.0 * radius * math.cos(omega)
    second = -(radius * radius)
    wave = np.zeros(count, dtype=np.float64)
    for index in range(2, count):
        wave[index] = excitation[index] + first * wave[index - 1] + second * wave[index - 2]
    peak = float(np.max(np.abs(wave))) or 1.0
    samples = np.clip(wave / peak * 12000.0, -32767, 32767).astype("<i2")
    return samples.tobytes()


def test_same_harmonic_voice_matches_and_a_different_pitch_does_not(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("HOLIX_HOME", str(tmp_path))
    saved = voice_vector(_vowel(120, 700), 16000)
    close = voice_vector(_vowel(124, 760), 16000)
    other = voice_vector(_vowel(210, 1400), 16000)
    assert same_voice(saved, close)
    assert not same_voice(saved, other)


def test_print_route_needs_four_phrases(monkeypatch, tmp_path) -> None:
    import base64

    from api.deps import verify_api_key
    from api.routers.voice_live import router
    from core.voice.pcm import pcm_to_wav
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    monkeypatch.setenv("HOLIX_HOME", str(tmp_path))
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[verify_api_key] = lambda: {"permissions": ["read", "write"], "id": 1}
    client = TestClient(app)
    one = base64.b64encode(pcm_to_wav(_vowel(120, 700), 16000)).decode()
    short = client.post("/v1/voice/print", json={"clips": [one]})
    assert short.status_code == 400
    four = client.post("/v1/voice/print", json={"clips": [one, one, one, one]})
    assert four.status_code == 200
    assert four.json()["enrolled"] is True
    assert client.get("/v1/voice/print").json()["enrolled"] is True


def test_remembered_voice_accepts_only_itself(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("HOLIX_HOME", str(tmp_path))
    lock = SpeakerLock("default")
    assert lock.enrolled() is False
    assert lock.accepts(_vowel(120, 700), 16000) is True
    phrases = [
        (_vowel(120, 700), 16000),
        (_vowel(118, 680), 16000),
        (_vowel(122, 740), 16000),
        (_vowel(124, 760), 16000),
    ]
    with pytest.raises(ValueError, match="четыре"):
        lock.remember(phrases[:3])
    lock.remember(phrases)
    assert lock.enrolled() is True
    assert lock.accepts(_vowel(121, 720), 16000) is True
    assert lock.accepts(_vowel(210, 1400), 16000) is False
    with pytest.raises(ValueError, match="подольше"):
        lock.remember([(_vowel(120, 700), 16000)] * 3 + [(b"\x00\x00" * 100, 16000)])


class _Reject:
    def enrolled(self) -> bool:
        return True

    def accepts(self, pcm: bytes, sample_rate: int) -> bool:
        return False


@pytest.mark.asyncio
async def test_a_rejected_voice_does_not_start_a_turn() -> None:
    hooks = ScriptHooks(["нельзя"])
    session = LiveVoiceSession(
        hooks,
        end_silence_ms=80,
        start_frames=2,
        speech_rms=400,
        speaker=_Reject(),
    )
    found: list = []

    async def consume() -> None:
        async for event in session.events():
            found.append(event)
            if event.type == "trace" and "Чужой голос" in event.text:
                session.close()
                return

    task = asyncio.create_task(consume())
    await asyncio.sleep(0.05)
    session.push_pcm(_silence(160) + _tone(300) + _silence(200))
    await asyncio.wait_for(task, timeout=3)
    assert hooks.heard == []
    assert not any(event.type == "transcript" for event in found)


@pytest.mark.asyncio
async def test_a_rejected_voice_during_a_reply_does_not_take_the_turn() -> None:
    hooks = ScriptHooks(["Готово, это ответ агента."], pause=0.45)
    session = LiveVoiceSession(
        hooks,
        end_silence_ms=80,
        start_frames=2,
        barge_frames=2,
        speech_rms=400,
        speaker=_Reject(),
    )
    found: list = []

    async def consume() -> None:
        async for event in session.events():
            found.append(event)
            if event.type == "agent" and event.final:
                session.close()
                return

    task = asyncio.create_task(consume())
    await asyncio.sleep(0.05)
    session.submit_text("напомни позвонить")
    for _ in range(40):
        if session.state == "thinking":
            break
        await asyncio.sleep(0.02)
    session.push_pcm(_silence(200))
    session.push_pcm(_voice(240) + _silence(200))
    await asyncio.wait_for(task, timeout=3)
    assert hooks.heard == []
    assert not any(event.type == "barge_in" for event in found)
    assert not any(event.type == "trace" and "Чужой голос" in event.text for event in found)
    assert [event.text for event in found if event.type == "transcript"] == ["напомни позвонить"]
    assert hooks.spoken == ["Готово, это ответ агента."]
