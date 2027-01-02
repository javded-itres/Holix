"""Live voice turn-taking and Asterisk AudioSocket framing."""

from __future__ import annotations

import array
import asyncio
import json
import math
import uuid
from types import SimpleNamespace

import pytest
from core.voice.audiosocket import (
    AUDIO,
    HANGUP,
    UUID,
    conversation_id_from_uuid,
    encode_packet,
    handle_audiosocket,
    read_packet,
    start_audiosocket_server,
)
from core.voice.live import LiveVoiceSession, VoiceCue, VoiceEvent, VoiceNote
from core.voice.pcm import pcm_is_voiced, pcm_to_wav, resample_pcm, take_spoken_piece, wav_to_pcm
from core.voice.stop import is_stop_command


def _tone(ms: int, *, rate: int = 16000, amplitude: int = 8000) -> bytes:
    count = rate * ms // 1000
    samples = array.array(
        "h", [amplitude if index % 2 == 0 else -amplitude for index in range(count)]
    )
    return samples.tobytes()


def _silence(ms: int, *, rate: int = 16000) -> bytes:
    return bytes(rate * ms // 1000 * 2)


def _voice(ms: int, *, rate: int = 16000, amplitude: int = 6000, hz: float = 150) -> bytes:
    count = rate * ms // 1000
    samples = array.array(
        "h",
        [int(amplitude * math.sin(2 * math.pi * hz * index / rate)) for index in range(count)],
    )
    return samples.tobytes()


class ScriptHooks:
    def __init__(self, replies: list[str], *, pause: float = 0.0) -> None:
        self.replies = replies
        self.pause = pause
        self.spoken: list[str] = []
        self.heard: list[bytes] = []

    async def transcribe(self, pcm: bytes, sample_rate: int) -> str:
        self.heard.append(pcm)
        return "привет"

    async def reply(self, text: str, conversation_id: str, cancel: asyncio.Event):
        for piece in self.replies:
            if cancel.is_set():
                return
            if self.pause:
                await asyncio.sleep(self.pause)
            if cancel.is_set():
                return
            yield piece

    async def synthesize(self, text: str, sample_rate: int, cancel: asyncio.Event):
        self.spoken.append(text)
        if cancel.is_set():
            return
        yield b"\x10\x00" * 320


async def _collect(session: LiveVoiceSession, until: str) -> list[VoiceEvent]:
    found: list[VoiceEvent] = []

    async def consume() -> None:
        async for event in session.events():
            found.append(event)
            done = event.type == until or (
                until == "final" and event.type == "agent" and event.final
            )
            if done:
                session.close()
                return

    await asyncio.wait_for(consume(), timeout=3)
    return found


@pytest.mark.asyncio
async def test_utterance_is_transcribed_and_spoken() -> None:
    hooks = ScriptHooks(["Здравствуйте, это Холикс. "])
    session = LiveVoiceSession(
        hooks,
        end_silence_ms=100,
        start_frames=2,
        barge_frames=2,
        speech_rms=400,
    )
    task = asyncio.create_task(_collect(session, "final"))
    await asyncio.sleep(0.02)
    session.push_pcm(_silence(160) + _tone(180) + _silence(180))
    events = await task
    assert any(event.type == "transcript" and event.text == "привет" for event in events)
    assert any(event.type == "audio" and event.pcm for event in events)
    assert hooks.spoken == ["Здравствуйте, это Холикс."]
    assert any(event.type == "state" and event.state == "speaking" for event in events)


@pytest.mark.asyncio
async def test_text_only_keeps_the_reply_and_skips_speech() -> None:
    hooks = ScriptHooks(["Ответ текстом. "])
    session = LiveVoiceSession(hooks, end_silence_ms=100, start_frames=2, barge_frames=2)
    session.set_text_only(True)
    task = asyncio.create_task(_collect(session, "final"))
    await asyncio.sleep(0.02)
    session.submit_text("привет")
    events = await task
    assert any(event.type == "agent" and "Ответ текстом" in event.text for event in events)
    assert not any(event.type == "audio" for event in events)
    assert hooks.spoken == []


@pytest.mark.asyncio
async def test_voice_while_playing_does_not_cut_the_reply() -> None:
    class LongSpeak(ScriptHooks):
        async def synthesize(self, text, sample_rate, cancel):
            self.spoken.append(text)
            if cancel.is_set():
                return
            yield b"\x10\x00" * sample_rate

    hooks = LongSpeak(
        ["Первая фраза длинная. ", "Вторая фраза длинная."],
        pause=0.4,
    )
    session = LiveVoiceSession(
        hooks,
        end_silence_ms=80,
        start_frames=2,
        barge_frames=2,
        speech_rms=400,
    )
    task = asyncio.create_task(_collect(session, "final"))
    await asyncio.sleep(0.02)
    session.push_pcm(_silence(160) + _tone(160) + _silence(160))
    for _ in range(50):
        if session._playing():
            break
        await asyncio.sleep(0.02)
    assert session._playing(), "reply audio never started"
    session.push_pcm(_voice(160))
    events = await task
    assert not any(event.type == "barge_in" for event in events)
    assert [item.strip() for item in hooks.spoken] == [
        "Первая фраза длинная.",
        "Вторая фраза длинная.",
    ]


@pytest.mark.asyncio
async def test_room_noise_does_not_barge_in() -> None:
    class LongSpeak(ScriptHooks):
        async def synthesize(self, text, sample_rate, cancel):
            self.spoken.append(text)
            if cancel.is_set():
                return
            yield b"\x10\x00" * sample_rate

    hooks = LongSpeak(["Первая фраза длинная. ", "Вторая фраза длинная."], pause=0.4)
    session = LiveVoiceSession(
        hooks,
        end_silence_ms=80,
        start_frames=2,
        barge_frames=2,
        speech_rms=400,
    )
    task = asyncio.create_task(_collect(session, "final"))
    await asyncio.sleep(0.02)
    session.push_pcm(_silence(160) + _tone(160) + _silence(160))
    for _ in range(50):
        if session._playing():
            break
        await asyncio.sleep(0.02)
    assert session._playing()
    session.push_pcm(_tone(240, amplitude=8000))
    session.push_pcm(_tone(240, amplitude=500))
    session.push_pcm(_voice(240, amplitude=200))
    events = await task
    assert not any(event.type == "barge_in" for event in events)
    assert [item.strip() for item in hooks.spoken] == [
        "Первая фраза длинная.",
        "Вторая фраза длинная.",
    ]


def test_stop_words_are_only_the_command() -> None:
    for phrase in ("стоп", "Стоп!", "остановить", "останови", "прекрати", "закончи пожалуйста"):
        assert is_stop_command(phrase)
    assert not is_stop_command("расскажи как закончить")
    assert not is_stop_command("не стоп")


@pytest.mark.asyncio
async def test_stop_word_cancels_a_tool_turn() -> None:
    class Working(ScriptHooks):
        def __init__(self) -> None:
            super().__init__([])
            self.calls = 0

        async def transcribe(self, pcm: bytes, sample_rate: int) -> str:
            self.heard.append(pcm)
            self.calls += 1
            return "привет" if self.calls == 1 else "стоп"

        async def reply(self, text: str, conversation_id: str, cancel: asyncio.Event):
            yield VoiceCue(kind="tool", value="run", name="shell")
            while not cancel.is_set():
                await asyncio.sleep(0.02)
            if False:
                yield ""

    hooks = Working()
    session = LiveVoiceSession(
        hooks,
        end_silence_ms=80,
        start_frames=2,
        barge_frames=2,
        speech_rms=400,
    )
    task = asyncio.create_task(_collect(session, "barge_in"))
    await asyncio.sleep(0.02)
    session.push_pcm(_silence(160) + _tone(160) + _silence(160))
    for _ in range(40):
        if session._tools_running:
            break
        await asyncio.sleep(0.02)
    assert session._tools_running
    session.push_pcm(_voice(220) + _silence(200))
    events = await task
    assert any(event.type == "barge_in" for event in events)
    assert hooks.spoken == []


@pytest.mark.asyncio
async def test_voice_while_thinking_lets_the_turn_finish() -> None:
    hooks = ScriptHooks(["готово"], pause=0.45)
    session = LiveVoiceSession(
        hooks,
        end_silence_ms=80,
        start_frames=2,
        barge_frames=2,
        speech_rms=400,
    )
    task = asyncio.create_task(_collect(session, "final"))
    await asyncio.sleep(0.02)
    session.push_pcm(_silence(160) + _tone(160) + _silence(160))
    for _ in range(40):
        if session.state == "thinking":
            break
        await asyncio.sleep(0.02)
    assert session.state == "thinking"
    session.push_pcm(_voice(220))
    events = await task
    assert not any(event.type == "barge_in" for event in events)
    assert hooks.spoken == ["готово"]


@pytest.mark.asyncio
async def test_voice_does_not_cancel_a_running_tool() -> None:
    class Working(ScriptHooks):
        async def reply(self, text: str, conversation_id: str, cancel: asyncio.Event):
            yield VoiceCue(kind="tool", value="run", name="shell")
            await asyncio.sleep(0.35)
            if cancel.is_set():
                return
            yield VoiceCue(kind="tool", value="done", name="shell")
            yield "готово"

    hooks = Working(["готово"])
    session = LiveVoiceSession(
        hooks,
        end_silence_ms=80,
        start_frames=2,
        barge_frames=2,
        speech_rms=400,
    )
    task = asyncio.create_task(_collect(session, "final"))
    await asyncio.sleep(0.02)
    session.push_pcm(_silence(160) + _tone(160) + _silence(160))
    for _ in range(40):
        if session._tools_running:
            break
        await asyncio.sleep(0.02)
    assert session._tools_running
    session.push_pcm(_voice(220) + _silence(200))
    events = await task
    assert not any(event.type == "barge_in" for event in events)
    assert hooks.spoken == ["готово"]


@pytest.mark.asyncio
async def test_saved_voice_does_not_cut_the_reply() -> None:
    class LongSpeak(ScriptHooks):
        async def synthesize(self, text, sample_rate, cancel):
            self.spoken.append(text)
            if cancel.is_set():
                return
            yield b"\x10\x00" * sample_rate

    class Owner:
        def enrolled(self) -> bool:
            return True

        def accepts(self, pcm: bytes, sample_rate: int) -> bool:
            return True

    hooks = LongSpeak(["Первая фраза длинная. ", "Вторая фраза длинная."], pause=0.4)
    session = LiveVoiceSession(
        hooks,
        end_silence_ms=80,
        start_frames=2,
        barge_frames=2,
        speech_rms=400,
        speaker=Owner(),
    )
    task = asyncio.create_task(_collect(session, "final"))
    await asyncio.sleep(0.02)
    session.push_pcm(_silence(160) + _tone(160) + _silence(160))
    for _ in range(50):
        if session._playing():
            break
        await asyncio.sleep(0.02)
    assert session._playing()
    session.push_pcm(_voice(160))
    events = await task
    assert not any(event.type == "barge_in" for event in events)
    assert [item.strip() for item in hooks.spoken] == [
        "Первая фраза длинная.",
        "Вторая фраза длинная.",
    ]


@pytest.mark.asyncio
async def test_interrupt_while_thinking_cancels_the_turn() -> None:
    hooks = ScriptHooks(["Готово, это ответ агента."], pause=0.6)
    session = LiveVoiceSession(
        hooks,
        end_silence_ms=80,
        start_frames=2,
        barge_frames=2,
        speech_rms=400,
    )
    task = asyncio.create_task(_collect(session, "barge_in"))
    await asyncio.sleep(0.02)
    session.submit_text("напомни позвонить")
    for _ in range(40):
        if session.state == "thinking":
            break
        await asyncio.sleep(0.02)
    assert session.state == "thinking"
    await session.interrupt()
    events = await task
    assert any(event.type == "barge_in" for event in events)
    assert hooks.spoken == []


@pytest.mark.asyncio
async def test_noise_while_thinking_does_not_cancel_the_turn() -> None:
    hooks = ScriptHooks(["Готово, это ответ агента."], pause=0.45)
    session = LiveVoiceSession(
        hooks,
        end_silence_ms=80,
        start_frames=2,
        barge_frames=2,
        speech_rms=400,
    )
    task = asyncio.create_task(_collect(session, "final"))
    await asyncio.sleep(0.02)
    session.push_pcm(_silence(160) + _tone(160) + _silence(160))
    await asyncio.sleep(0.08)
    assert not session._playing()
    session.push_pcm(_tone(280))
    events = await task
    assert not any(event.type == "barge_in" for event in events)
    assert hooks.spoken == ["Готово, это ответ агента."]


@pytest.mark.asyncio
async def test_steady_room_noise_does_not_start_a_turn() -> None:
    hooks = ScriptHooks(["не должно"])
    session = LiveVoiceSession(hooks, end_silence_ms=80, start_frames=2, speech_rms=180)
    found: list[VoiceEvent] = []

    async def consume() -> None:
        async for event in session.events():
            found.append(event)

    task = asyncio.create_task(consume())
    await asyncio.sleep(0.02)
    session.push_pcm(_tone(800, amplitude=400))
    await asyncio.sleep(0.05)
    session.close()
    await task
    assert not any(event.type == "transcript" for event in found)
    assert hooks.heard == []


@pytest.mark.asyncio
async def test_notes_are_shown_and_typed_text_skips_the_microphone() -> None:
    class NoteHooks(ScriptHooks):
        async def reply(self, text, conversation_id, cancel):
            yield VoiceNote("смотрю календарь")
            async for piece in super().reply(text, conversation_id, cancel):
                yield piece

    hooks = NoteHooks(["Готово, записал."])
    session = LiveVoiceSession(hooks, end_silence_ms=80, start_frames=2)
    task = asyncio.create_task(_collect(session, "final"))
    await asyncio.sleep(0.02)
    session.submit_text("напомни позвонить")
    events = await task
    assert any(event.type == "trace" and "календарь" in event.text for event in events)
    assert any(event.type == "transcript" and event.text == "напомни позвонить" for event in events)
    assert hooks.spoken == ["Готово, записал."]
    assert hooks.heard == []


def test_voiced_frame_is_a_spoken_pitch() -> None:
    assert pcm_is_voiced(_voice(40), 16000)
    assert not pcm_is_voiced(_tone(40, amplitude=8000), 16000)
    assert not pcm_is_voiced(_silence(40), 16000)


def test_resample_and_wav_roundtrip() -> None:
    pcm = _tone(40, rate=16000)
    down = resample_pcm(pcm, 16000, 8000)
    assert len(down) == len(pcm) // 2
    same = resample_pcm(pcm, 16000, 16000)
    assert same == pcm
    wav = pcm_to_wav(pcm, 16000)
    back, rate = wav_to_pcm(wav, default_rate=8000)
    assert rate == 16000
    assert back == pcm


def test_stt_proc_prints_transcript(monkeypatch, tmp_path, capsys) -> None:
    wav = tmp_path / "clip.wav"
    wav.write_bytes(b"RIFF")

    class _Transcriber:
        def __init__(self, config: object) -> None:
            del config

        async def transcribe(self, path: str, *, suffix: str = ".wav") -> str:
            assert path.endswith("clip.wav")
            assert suffix == ".wav"
            return "привет"

    monkeypatch.setattr(
        "integrations.telegram.voice_handler.resolve_whisper_config",
        lambda profile=None: object(),
    )
    monkeypatch.setattr(
        "integrations.telegram.voice_handler.VoiceTranscriber",
        _Transcriber,
    )
    from integrations.telegram.stt_proc import main

    assert main([str(wav)]) == 0
    assert capsys.readouterr().out == "привет"


def test_say_voice_picks_milena_for_russian() -> None:
    from core.voice.hooks import say_voice_for

    assert say_voice_for("Привет") == "Milena"
    assert say_voice_for("Hello") is None


def test_spoken_piece_splits_on_sentence() -> None:
    piece, rest = take_spoken_piece("Здравствуйте, это Холикс. Дальше текст")
    assert piece == "Здравствуйте, это Холикс."
    assert rest.startswith("Дальше")


def test_audiosocket_uuid() -> None:
    raw = uuid.UUID("12345678-1234-5678-1234-567812345678").bytes
    assert conversation_id_from_uuid(raw) == raw.hex()
    assert conversation_id_from_uuid(b"call-1") == "call-1"
    packet = encode_packet(AUDIO, b"\x00\x01")
    assert packet[:3] == bytes((AUDIO, 0, 2))


@pytest.mark.asyncio
async def test_audiosocket_call_writes_audio_back() -> None:
    heard: list[bytes] = []

    class OneShot:
        def __init__(self) -> None:
            self._audio: asyncio.Queue[bytes | None] = asyncio.Queue()
            self._events: asyncio.Queue[VoiceEvent | None] = asyncio.Queue()
            self._closed = False

        def push_pcm(self, pcm: bytes) -> None:
            heard.append(pcm)
            if not self._closed:
                self._events.put_nowait(VoiceEvent(type="audio", pcm=b"\x02\x00" * 160))

        def close(self) -> None:
            self._closed = True
            self._events.put_nowait(None)

        async def events(self):
            while True:
                event = await self._events.get()
                if event is None:
                    break
                yield event

    async def factory(conversation_id: str) -> OneShot:
        assert conversation_id
        return OneShot()

    server = await start_audiosocket_server("127.0.0.1", 0, factory)
    port = server.sockets[0].getsockname()[1]
    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(encode_packet(UUID, uuid.uuid4().bytes))
        writer.write(encode_packet(AUDIO, b"\x01\x00" * 160))
        await writer.drain()
        kind, payload = await asyncio.wait_for(read_packet(reader), timeout=2)
        assert kind == AUDIO
        assert payload.startswith(b"\x02\x00")
        assert heard
        writer.write(encode_packet(HANGUP, b""))
        await writer.drain()
        writer.close()
        await writer.wait_closed()
    finally:
        server.close()
        await server.wait_closed()


def test_handle_audiosocket_is_exported() -> None:
    assert handle_audiosocket is not None


def test_replay_is_one_reply_and_the_current_state() -> None:
    session = LiveVoiceSession(ScriptHooks([]))
    session._emit_now(VoiceEvent(type="state", state="thinking"))
    session._emit_now(VoiceEvent(type="transcript", text="привет", final=True))
    session._emit_now(VoiceEvent(type="cue", text="chat", state="mode"))
    session._emit_now(VoiceEvent(type="agent", text="Часть ", final=False))
    session._emit_now(VoiceEvent(type="agent", text="первая.", final=False))
    session._emit_now(VoiceEvent(type="agent", text="", final=True))
    session.state = "listening"
    session._emit_now(VoiceEvent(type="state", state="listening"))
    replay = session.replay()
    agents = [event for event in replay if event.type == "agent"]
    assert agents == [VoiceEvent(type="agent", text="Часть первая.", final=True)]
    assert [event.state for event in replay if event.type == "state"] == ["listening"]
    final = next(
        index for index, event in enumerate(replay) if event.type == "replay" and event.final
    )
    assert any(event.type == "cue" and event.text == "chat" for event in replay[final:])
    session.close()


def test_dialogue_owner_is_the_api_key() -> None:
    from api.routers.voice_live import _user_id

    assert _user_id({"id": 7}) == "7"
    assert _user_id({"bootstrap": True}) == "local"
    assert _user_id({"id": None}) == "local"
    assert _user_id({}) == "local"


@pytest.mark.asyncio
async def test_refresh_keeps_the_turn_and_replays_the_pending_tool(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("HOLIX_HOME", str(tmp_path))
    from core.voice.rooms import story_path

    started = asyncio.Event()
    release = asyncio.Event()

    class Hold(ScriptHooks):
        async def reply(self, text, conversation_id, cancel):
            started.set()
            await release.wait()
            if cancel.is_set():
                return
            yield "готово"

    session = LiveVoiceSession(Hold([]))
    session._story_path = story_path("default", "user-7")
    try:
        session.submit_text("найди файл")
        await asyncio.wait_for(started.wait(), timeout=2)
        session._pending_tools.add("tool-1")
        session._emit_now(
            VoiceEvent(
                type="tool",
                text="команда",
                tool_id="tool-1",
                tool_name="run_terminal_command",
                tool_args="ls",
            )
        )
        detached, earlier = session.attach()
        assert all(event.text != "после" for event in earlier)
        session._emit_now(VoiceEvent(type="transcript", text="после", final=True))
        assert detached.get_nowait().text == "после"
        session.detach(detached)
        assert session._turn is not None and not session._turn.done()
        assert "tool-1" in session._pending_tools
        assert session.closed is False

        fresh, replay = session.attach()
        assert any(event.type == "transcript" and event.text == "найди файл" for event in replay)
        assert any(event.type == "tool" and event.tool_id == "tool-1" for event in replay)
        assert replay[0].type == "replay" and replay[0].final is False
        assert any(event.type == "replay" and event.final for event in replay)
        saved = json.loads(session._story_path.read_text(encoding="utf-8"))
        assert [row["text"] for row in saved if row["type"] == "transcript"] == [
            "найди файл",
            "после",
        ]
        assert all(row["type"] in {"transcript", "agent", "media"} for row in saved)
        while not session._events.empty():
            session._events.get_nowait()
        session._emit_now(VoiceEvent(type="audio", pcm=b"\x00\x01"))
        assert fresh.get_nowait().type == "audio"
        assert session._events.empty()

        release.set()
        seen: list[VoiceEvent] = []
        while True:
            event = await asyncio.wait_for(fresh.get(), timeout=2)
            seen.append(event)
            if event.type == "agent" and event.final:
                break
        assert any(event.type == "agent" and event.text == "готово" for event in seen)
        assert session._turn is not None and session._turn.done()
        session.close()
        assert "tool-1" not in session._pending_tools
        assert session.closed
    finally:
        release.set()
        session.close()


@pytest.mark.asyncio
async def test_room_reloads_the_chat_for_the_same_user(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("HOLIX_HOME", str(tmp_path))
    from core.voice.rooms import DialogueRooms, story_path

    path = story_path("default", "local", "voice")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            [
                {"type": "transcript", "text": "привет", "final": True},
                {"type": "cue", "text": "run", "state": "tool"},
                {"type": "agent", "text": "я здесь", "final": True},
            ]
        ),
        encoding="utf-8",
    )
    book = DialogueRooms()
    opened: list[LiveVoiceSession] = []

    async def factory() -> LiveVoiceSession:
        session = LiveVoiceSession(ScriptHooks(["ок"]))
        opened.append(session)
        return session

    try:
        first = await book.acquire("default", "local", factory)
        second = await book.acquire("default", "local", factory)
        assert first is second
        assert len(opened) == 1
        replay = first.replay()
        assert any(event.type == "transcript" and event.text == "привет" for event in replay)
        assert any(event.type == "agent" and event.text == "я здесь" for event in replay)
        ordered = [event.type for event in replay if event.type in {"transcript", "cue", "agent"}]
        assert ordered == ["transcript", "cue", "agent"]
        tool = next(event for event in replay if event.type == "cue")
        assert tool.state == "tool"
        assert tool.text == "run"
        first.close()
        third = await book.acquire("default", "local", factory)
        assert third is not first
        assert any(event.text == "привет" for event in third.replay())
    finally:
        for session in opened:
            session.close()
            worker = session._worker
            if worker is not None:
                await asyncio.wait_for(worker, timeout=2)


def test_file_tab_hears_the_current_workspace(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("HOLIX_HOME", str(tmp_path))
    root = tmp_path / "workspace"
    root.mkdir()
    agent = SimpleNamespace(config=SimpleNamespace(workspace_root=str(root)))
    hooks = SimpleNamespace(_agent=agent, _profile="dialogue", confirm_tools=False)
    session = LiveVoiceSession(hooks, conversation_id="voice-desk")
    try:
        cue = [event for event in session.replay() if event.state == "workspace"]
        assert cue[-1].text == str(root.resolve())
        other = tmp_path / "other"
        other.mkdir()
        assert session.pin_workspace(str(other)) == str(other.resolve())
        told = [event for event in session.replay() if event.state == "workspace"]
        assert told[-1].text == str(other.resolve())
        session.announce_workspace()
        event = session._events.get_nowait()
        assert event.type == "cue" and event.state == "workspace"
        assert event.text == str(other.resolve())
        phone = "/var/mobile/Containers/Data/Application/phone/Documents/Чертежи"
        assert session.pin_workspace(phone, phone=True) == phone
        assert session.current_workspace() == phone
        assert phone in session.device_context()
        assert "device_action" in session.device_context()
        assert session.pin_workspace(str(other)) == str(other.resolve())
        assert session.device_context() == ""
        assert session.current_workspace() == str(other.resolve())
    finally:
        session.close()


@pytest.mark.asyncio
async def test_recap_is_a_footnote_not_a_chat_line(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("HOLIX_HOME", str(tmp_path))
    from core.runtime.session_recap import recap_transcript, store_recap

    messages = [
        {"role": "user", "content": "Поправь кнопку"},
        {"role": "assistant", "content": "Кнопка стоит отдельно."},
    ]
    store_recap(
        "dialogue",
        "voice-desk",
        "Мы развели кнопку и текст.",
        recap_transcript(messages),
    )

    async def history(conversation_id: str, limit: int = 24) -> list[dict[str, str]]:
        del conversation_id, limit
        return messages

    agent = SimpleNamespace(
        config=SimpleNamespace(workspace_root=""),
        get_conversation_history=history,
        client=object(),
        model="m",
    )
    hooks = SimpleNamespace(_agent=agent, _profile="dialogue", confirm_tools=False)
    session = LiveVoiceSession(hooks, conversation_id="voice-desk")
    try:
        cues = [event for event in session.replay() if event.state == "recap"]
        assert cues[-1].text == "Мы развели кнопку и текст."
        assert all(getattr(event, "state", "") != "recap" for event in session._story)
        pending = session._recap_task
        if pending is not None and not pending.done():
            pending.cancel()
            try:
                await pending
            except asyncio.CancelledError:
                pass

        async def newer(*_args, **_kwargs) -> str:
            return "Мы закрыли просмотр картинки."

        monkeypatch.setattr("core.runtime.session_recap.recap_for_messages", newer)
        await session._refresh_recap()
        seen = []
        while True:
            try:
                seen.append(session._events.get_nowait())
            except asyncio.QueueEmpty:
                break
        recaps = [event for event in seen if event.state == "recap"]
        assert recaps[-1].text == "Мы закрыли просмотр картинки."
        assert all(getattr(event, "state", "") != "recap" for event in session._story)
    finally:
        session.close()


@pytest.mark.asyncio
async def test_begin_conversation_keeps_each_story(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("HOLIX_HOME", str(tmp_path))
    from core.voice.rooms import DialogueRooms, story_path

    book = DialogueRooms()

    async def factory() -> LiveVoiceSession:
        return LiveVoiceSession(ScriptHooks(["ок"]), conversation_id="voice-a")

    session = await book.acquire("default", "local", factory)
    session._append_story(VoiceEvent(type="transcript", text="первый", final=True))
    session.save_story()
    created = session.begin_conversation("voice-b")
    assert created == "voice-b"
    assert session.conversation_id == "voice-b"
    session._append_story(VoiceEvent(type="transcript", text="второй", final=True))
    session.save_story()
    session.begin_conversation("voice-a")
    replay = session.replay()
    assert any(event.text == "первый" for event in replay)
    assert all(event.text != "второй" for event in replay)
    first = json.loads(story_path("default", "local", "voice-a").read_text(encoding="utf-8"))
    second = json.loads(story_path("default", "local", "voice-b").read_text(encoding="utf-8"))
    assert [row["text"] for row in first] == ["первый"]
    assert [row["text"] for row in second] == ["второй"]
    session.close()


@pytest.mark.asyncio
async def test_ask_stays_in_the_story(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("HOLIX_HOME", str(tmp_path))
    from core.voice.rooms import DialogueRooms, story_path

    book = DialogueRooms()

    async def factory() -> LiveVoiceSession:
        return LiveVoiceSession(ScriptHooks(["ок"]), conversation_id="voice-a")

    session = await book.acquire("default", "local", factory)
    session._remember(
        VoiceEvent(
            type="ask",
            text="Включить terminal?",
            tool_id="subq_1",
            tool_name="ask_user",
            tool_args='{"reason":"нет shell","questions":[{"id":"q","prompt":"Включить terminal?"}]}',
        )
    )
    rows = json.loads(story_path("default", "local", "voice-a").read_text(encoding="utf-8"))
    assert rows[-1]["type"] == "ask"
    assert rows[-1]["id"] == "subq_1"
    assert "terminal" in rows[-1]["text"]
    session._story.clear()
    session.load_story()
    replay = [event for event in session.replay() if event.type == "ask"]
    assert len(replay) == 1
    assert replay[0].tool_id == "subq_1"
    session._finish_ask("subq_1", '{"answers":{"q":["yes"]}}')
    done = [event for event in session.replay() if event.type == "ask"]
    assert done[0].state == "done"
    assert "yes" in done[0].tool_args
    session.close()


@pytest.mark.asyncio
async def test_tool_cues_stay_in_the_story(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("HOLIX_HOME", str(tmp_path))
    from core.voice.rooms import story_path

    session = LiveVoiceSession(ScriptHooks(["ок"]), conversation_id="bot-mail")
    session._story_path = story_path("default", "local", "bot-mail")
    session._remember(VoiceEvent(type="cue", text="react", state="mode"))
    session._remember(
        VoiceEvent(type="cue", text="run", state="tool", tool_name="shell", tool_args="ls")
    )
    session._remember(VoiceEvent(type="agent", text="готово", final=True))
    rows = json.loads(session._story_path.read_text(encoding="utf-8"))
    assert [row["type"] for row in rows] == ["cue", "agent"]
    assert rows[0]["state"] == "tool"
    assert rows[0]["name"] == "shell"
    assert rows[0]["args"] == "ls"
    assert rows[0]["text"] == "run"
    session._story.clear()
    session.load_story()
    replay = [
        event
        for event in session.replay()
        if event.type in {"cue", "agent"} and event.state != "mode"
    ]
    assert [(event.type, event.state, event.tool_name or event.text) for event in replay] == [
        ("cue", "tool", "shell"),
        ("agent", "", "готово"),
    ]
    session.close()


@pytest.mark.asyncio
async def test_parallel_rooms_keep_both_conversations(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("HOLIX_HOME", str(tmp_path))
    from core.voice.rooms import DialogueRooms

    book = DialogueRooms()
    opened: list[LiveVoiceSession] = []

    async def factory(name: str):
        async def build() -> LiveVoiceSession:
            session = LiveVoiceSession(ScriptHooks(["ок"]), conversation_id=name)
            opened.append(session)
            return session

        return build

    try:
        first = await book.acquire("default", "local", await factory("voice-a"), "voice-a")
        second = await book.acquire("default", "local", await factory("voice-b"), "voice-b")
        assert first is not second
        assert first.conversation_id == "voice-a"
        assert second.conversation_id == "voice-b"
        again = await book.acquire("default", "local", await factory("voice-a"), "voice-a")
        assert again is first
        book.drop("default", "local", "voice-a")
        assert book._rooms.get(("default", "local", "voice-b")) is second
    finally:
        for session in opened:
            session.close()
