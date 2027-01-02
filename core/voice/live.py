"""Realtime voice turn-taking with barge-in.

Audio in and out is PCM16 mono. A transport (browser WebSocket or Asterisk
AudioSocket) pushes frames and reads events. Speech is detected locally.
When the caller talks over the agent, the current reply is cancelled.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Protocol

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class VoiceEvent:
    """One message from a live voice session to its transport."""

    type: str
    text: str = ""
    final: bool = False
    pcm: bytes = b""
    state: str = ""
    tool_id: str = ""
    tool_name: str = ""
    tool_args: str = ""
    speaker: str = ""


@dataclass(frozen=True)
class VoiceNote:
    """A line to show in the transcript. It is not spoken aloud."""

    text: str


class VoiceSpeaker(Protocol):
    """One remembered voice. A missing print still accepts the caller."""

    def enrolled(self) -> bool: ...

    def accepts(self, pcm: bytes, sample_rate: int) -> bool: ...


_STRANGER = "Чужой голос. Команду не принимаю."


@dataclass(frozen=True)
class VoiceCue:
    """Visual hint for the dialogue page. It is not spoken and not logged."""

    kind: str
    value: str
    name: str = ""
    detail: str = ""


class VoiceHooks(Protocol):
    """STT, agent, and TTS used by a live session. Tests pass fakes."""

    async def transcribe(self, pcm: bytes, sample_rate: int) -> str: ...

    def reply(
        self,
        text: str,
        conversation_id: str,
        cancel: asyncio.Event,
    ) -> AsyncIterator[str | VoiceNote | VoiceCue]: ...

    def synthesize(
        self,
        text: str,
        sample_rate: int,
        cancel: asyncio.Event,
    ) -> AsyncIterator[bytes]: ...


@dataclass
class EndpointDetector:
    """Energy VAD. ``feed`` returns ``start`` and ``end`` markers."""

    sample_rate: int
    speech_rms: float = 180.0
    adaptive: bool = True
    noise_ratio: float = 2.2
    barge_ratio: float = 4.0
    barge_rms: float = 900.0
    calibrate_frames: int = 6
    frame_ms: int = 20
    start_frames: int = 3
    barge_frames: int = 6
    end_silence_ms: int = 1200
    max_utterance_ms: int = 30_000
    last_rms: float = 0.0
    _pending: bytearray = field(default_factory=bytearray)
    _speech: bytearray = field(default_factory=bytearray)
    _preroll: bytearray = field(default_factory=bytearray)
    _in_speech: bool = False
    _hot_frames: int = 0
    _silence_ms: int = 0
    _noise: float = 0.0
    _calibrated: int = 0

    def __post_init__(self) -> None:
        samples = max(1, self.sample_rate * self.frame_ms // 1000)
        self.frame_bytes = samples * 2

    def reset(self) -> None:
        self._pending.clear()
        self._speech.clear()
        self._preroll.clear()
        self._in_speech = False
        self._hot_frames = 0
        self._silence_ms = 0

    def _hot(self, level: float, frame: bytes, *, interrupt: bool) -> bool:
        """Speech is louder than the room. A steady noise floor is not speech.

        An interruption has to be a nearby voice: louder than the room and
        pitched like speech. Fans, clinks and distant noise stay below that.
        """
        floor = self.barge_rms if interrupt else self.speech_rms
        ratio = self.barge_ratio if interrupt else self.noise_ratio
        threshold = floor
        if self.adaptive:
            threshold = max(threshold, self._noise * ratio)
        if level < threshold:
            return False
        if not interrupt:
            return True
        from core.voice.pcm import pcm_is_voiced

        return pcm_is_voiced(frame, self.sample_rate)

    def feed(self, pcm: bytes, *, interrupt: bool) -> list[tuple[str, bytes]]:
        from core.voice.pcm import pcm_rms

        events: list[tuple[str, bytes]] = []
        self._pending.extend(pcm)
        needed = self.barge_frames if interrupt else self.start_frames
        while len(self._pending) >= self.frame_bytes:
            frame = bytes(self._pending[: self.frame_bytes])
            del self._pending[: self.frame_bytes]
            level = pcm_rms(frame)
            self.last_rms = level
            # The first frames are the room, including a loud AGC floor.
            if self.adaptive and not self._in_speech and self._calibrated < self.calibrate_frames:
                self._calibrated += 1
                self._noise = level if self._calibrated == 1 else (self._noise + level) / 2
                self._preroll.extend(frame)
                keep = self.frame_bytes * 8
                if len(self._preroll) > keep:
                    del self._preroll[:-keep]
                continue
            hot = self._hot(level, frame, interrupt=interrupt)
            if not self._in_speech:
                if hot:
                    self._hot_frames += 1
                    self._preroll.extend(frame)
                    if self._hot_frames >= needed:
                        self._in_speech = True
                        self._speech = bytearray(self._preroll)
                        self._silence_ms = 0
                        events.append(("start", b""))
                else:
                    self._hot_frames = 0
                    self._noise = self._noise * 0.85 + level * 0.15
                    self._preroll.extend(frame)
                    keep = self.frame_bytes * 8
                    if len(self._preroll) > keep:
                        del self._preroll[:-keep]
                continue
            self._speech.extend(frame)
            if hot:
                self._silence_ms = 0
            else:
                self._silence_ms += self.frame_ms
            uttered_ms = len(self._speech) * 1000 // max(self.sample_rate * 2, 1)
            if self._silence_ms >= self.end_silence_ms or uttered_ms >= self.max_utterance_ms:
                events.append(("end", bytes(self._speech)))
                self._in_speech = False
                self._speech.clear()
                self._preroll.clear()
                self._hot_frames = 0
                self._silence_ms = 0
        return events


def _tool_args_preview(arguments: object) -> str:
    """Short lines for the dialogue card. Large values stay off the page."""
    if not isinstance(arguments, dict):
        return ""
    lines: list[str] = []
    for key, value in list(arguments.items())[:8]:
        if isinstance(value, str):
            text = value
        else:
            import json

            text = json.dumps(value, ensure_ascii=False)
        text = " ".join(text.split())
        if len(text) > 180:
            text = text[:180] + "…"
        lines.append(f"{key}: {text}")
    return "\n".join(lines)


def _last_output_line(output: str) -> str:
    for line in reversed((output or "").splitlines()):
        text = " ".join(line.split())
        if text:
            return text[:180]
    return ""


def _output_says_failed(output: str) -> bool:
    text = output or ""
    return "Traceback (most recent call last)" in text or text.lstrip().startswith("Error:")


def _task_failed(status: str, code: object, output: str) -> bool:
    if status == "killed":
        return False
    if status == "failed":
        return True
    if isinstance(code, int) and code not in {0, -1}:
        return True
    return _output_says_failed(output)


def _task_status_line(
    label: str,
    *,
    status: str,
    code: object,
    output: str,
    failed: bool,
) -> str:
    if status == "killed":
        return f"Задача остановлена: {label}"
    if failed:
        tail = _last_output_line(output)
        extra = f" {tail}" if tail else ""
        if isinstance(code, int) and code not in {0, -1}:
            return f"Задача упала: {label} (код {code}).{extra}"[:300]
        return f"Задача упала: {label}.{extra}"[:300]
    return f"Задача готова: {label}"


def _shown_media_file(output: str) -> bool:
    """True when the job output names an image or video that is already on disk."""
    from pathlib import Path

    from core.voice.media_shelf import media_kind, named_media

    for path in named_media(output):
        try:
            resolved = Path(path).expanduser()
        except (OSError, RuntimeError, ValueError):
            continue
        if resolved.is_file() and media_kind(resolved):
            return True
    return False


def _task_needs_agent(*, status: str, code: object, output: str, failed: bool) -> bool:
    """Wake the agent when a job finishes, including one whose file is already shown.

    A killed job stays quiet. A finished image still wakes the agent so a request
    that continues after the picture (a 3D model, an edit) does not stop.
    """
    del code, output, failed
    return status != "killed"


_CATCH_UP_SECONDS = 7200.0
# A successful job only resumes the chat when it finished recently. An older
# picture must not start a new turn every time the page reconnects.
_CONTINUE_SECONDS = 900.0
# Task ids already shown by a live listener. A reconnect in this process
# must not start a second turn for the same job.
_announced_task_ids: set[str] = set()


def _chat_tasks(profile: str, conversation_id: str) -> list[object]:
    """Running jobs in memory, plus finished ones stored for this chat."""
    from core.runtime.agent_tasks import _load_finished, get_agent_task_registry

    rows: list[object] = list(
        get_agent_task_registry().list_for(profile=profile, conversation_id=conversation_id)
    )
    seen = {str(getattr(task, "task_id", "") or "") for task in rows}
    for task in _load_finished(profile, conversation_id):
        task_id = str(getattr(task, "task_id", "") or "")
        if task_id and task_id not in seen:
            rows.append(task)
            seen.add(task_id)
    rows.sort(key=lambda task: float(getattr(task, "started_at", 0) or 0), reverse=True)
    return rows


def _newest_recent_failure(tasks: list[object], *, now: float) -> object | None:
    """The latest job to resume: a recent finish, or a failure from the last two hours."""
    latest_fail: object | None = None
    latest_fail_at = -1.0
    latest_done: object | None = None
    latest_done_at = -1.0
    for task in tasks:
        status = str(getattr(task, "status", "") or "")
        if status in {"", "running", "killed"}:
            continue
        finished = float(getattr(task, "finished_at", 0) or 0)
        age = now - finished
        if finished <= 0 or age < 0 or age > _CATCH_UP_SECONDS:
            continue
        output = str(getattr(task, "output", "") or "")
        code = getattr(task, "exit_code", None)
        if _task_failed(status, code, output):
            if finished > latest_fail_at:
                latest_fail = task
                latest_fail_at = finished
        elif age <= _CONTINUE_SECONDS and finished > latest_done_at:
            latest_done = task
            latest_done_at = finished
    if latest_done is not None and latest_done_at >= latest_fail_at:
        return latest_done
    return latest_fail


class LiveVoiceSession:
    """One caller. Push PCM, then iterate events until ``close``."""

    def __init__(
        self,
        hooks: VoiceHooks,
        *,
        sample_rate: int = 16000,
        output_rate: int | None = None,
        conversation_id: str = "voice",
        speaker: VoiceSpeaker | None = None,
        speech_rms: float = 180.0,
        end_silence_ms: int = 1200,
        start_frames: int = 3,
        barge_frames: int = 6,
        adaptive: bool = True,
    ) -> None:
        self.hooks = hooks
        self.sample_rate = sample_rate
        self.output_rate = output_rate or sample_rate
        self.conversation_id = conversation_id
        self.speaker = speaker
        self.state = "listening"
        self.detector = EndpointDetector(
            sample_rate,
            speech_rms=speech_rms,
            end_silence_ms=end_silence_ms,
            start_frames=start_frames,
            barge_frames=barge_frames,
            adaptive=adaptive,
        )
        self._audio: asyncio.Queue[bytes | None] = asyncio.Queue()
        self._events: asyncio.Queue[VoiceEvent | None] = asyncio.Queue()
        self._cancel = asyncio.Event()
        self._turn: asyncio.Task[None] | None = None
        self._closed = False
        self._level_frames = 0
        self._audible_until = 0.0
        self._hold_mic = False
        self._tools_running = 0
        self._device_wait: dict[str, asyncio.Future[str]] = {}
        self._stop_listen: asyncio.Task[None] | None = None
        self._pending_tools: set[str] = set()
        self._pending_plans: set[str] = set()
        self._tool_listener: object | None = None
        self._media_listener: object | None = None
        self._task_start_listener: object | None = None
        self._shown_media: set[str] = set()
        self._reported_tasks: set[str] = set()
        self._task_reports: list[tuple[str, str]] = []
        self._subscribers: list[asyncio.Queue[VoiceEvent | None]] = []
        self._story: list[VoiceEvent] = []
        self._tool_events: dict[str, VoiceEvent] = {}
        self._story_path: object | None = None
        self._story_owner: tuple[str, str] | None = None
        self._worker: asyncio.Task[None] | None = None
        self._event_consumers = 0
        self._fanout = threading.Lock()
        self.execution_mode = ""
        self.text_only = False
        # Custom agent bound to this dialogue (Agents tab). Voice turns carry no
        # ``say`` payload, so the binding lives on the session.
        self.run_agent = ""
        self._recap = ""
        # Phone folder the person picked. It is not a directory on the gateway.
        self._device_folder = ""
        try:
            self._watch_tools()
        except Exception:
            logger.exception("Voice session could not watch tool confirmations")
        try:
            self._watch_media()
        except Exception:
            logger.exception("Voice session could not watch generated media")
        try:
            asyncio.get_running_loop().create_task(self._catch_up_background_tasks())
        except RuntimeError:
            pass
        self._schedule_recap()
        try:
            from core.voice.skill_notice import bind_session

            bind_session(self)
        except Exception:
            logger.exception("Voice session could not watch skill proposals")

    def push_pcm(self, pcm: bytes) -> None:
        if pcm and not self._closed:
            self._audio.put_nowait(pcm)

    def set_execution_mode(self, mode: str) -> str:
        """Pin chat, react, plan, or hybrid. Empty and auto follow the utterance."""
        cleaned = (mode or "").strip().lower().replace("-", "_")
        if cleaned in {"plan", "planning"}:
            cleaned = "plan_and_execute"
        if cleaned in {"", "auto"}:
            cleaned = ""
        if cleaned not in {"", "chat", "react", "plan_and_execute", "hybrid"}:
            return self.execution_mode or "auto"
        self.execution_mode = cleaned
        if hasattr(self.hooks, "forced_mode"):
            self.hooks.forced_mode = cleaned
        return cleaned or "auto"

    def set_text_only(self, on: bool) -> None:
        """Skip speech synthesis. The reply still appears as text."""
        self.text_only = bool(on)

    def set_run_agent(self, name: str) -> str:
        """Bind the custom agent used by voice turns of this dialogue."""
        self.run_agent = (name or "").strip().lower()
        return self.run_agent

    def _steer_active_goal(self, text: str) -> bool:
        """A typed note during an active goal steers that turn instead of cancelling it."""
        busy = self._turn is not None and not self._turn.done()
        if not busy:
            return False
        profile = str(getattr(self.hooks, "profile", None) or "default")
        try:
            from core.runtime.session_goal import push_goal_steer, questions_blocked
        except Exception:
            return False
        if not questions_blocked(profile, self.conversation_id):
            return False
        if push_goal_steer(profile, self.conversation_id, text) is None:
            return False
        asyncio.create_task(self._emit(VoiceEvent(type="trace", text="Подсказка к цели принята")))
        return True

    def submit_text(
        self,
        text: str,
        mode: str = "",
        shown: str = "",
        *,
        run_agent: str = "",
        echo: bool = True,
    ) -> None:
        """Start a turn from typed text. The microphone is not required.

        ``shown`` is the chat line. ``text`` is what the agent reads, including
        a vision description of attached photos. ``run_agent`` binds a custom
        agent from the Agents tab to this turn. ``echo`` false keeps an
        internal wake-up out of the user transcript.
        """
        cleaned = text.strip()
        if not cleaned or self._closed:
            return
        from core.voice.stop import is_stop_command

        if is_stop_command(cleaned):
            asyncio.create_task(self._barge(reset_detector=True))
            return
        if self._steer_active_goal(cleaned):
            return
        if mode:
            self.set_execution_mode(mode)
        self._begin_turn(
            b"",
            text=cleaned,
            shown=(shown or "").strip(),
            run_agent=run_agent or None,
            echo=echo,
        )

    def decide_plan(self, review_id: str, choice: str, feedback: str = "") -> bool:
        """Answer a plan review the same way the Telegram client does."""
        from core.plan_review.review_guard import PlanReviewChoice, get_plan_review_guard

        mapping = {
            "confirm": PlanReviewChoice.CONFIRM_STEP,
            "confirm_step": PlanReviewChoice.CONFIRM_STEP,
            "auto": PlanReviewChoice.AUTO_EXECUTE,
            "auto_execute": PlanReviewChoice.AUTO_EXECUTE,
            "refine": PlanReviewChoice.REFINE,
            "reject": PlanReviewChoice.REJECT,
            "assumptions": PlanReviewChoice.PROCEED_ASSUMPTIONS,
        }
        picked = mapping.get((choice or "").strip().lower())
        guard = get_plan_review_guard()
        if picked is None or guard is None:
            return False
        return guard.resolve_review(review_id, picked, feedback)

    def handle_command(self, text: str) -> None:
        """Run a slash command through the same handler Telegram uses."""
        cmd = (text or "").strip()
        if not cmd:
            return
        asyncio.create_task(self._dispatch_command(cmd))

    async def _dispatch_command(self, cmd: str) -> None:
        from holix_sdk.host import AgentCommands, normalize_slash_input

        from core.voice.command_host import DialogueCommandHost

        host = DialogueCommandHost(self)
        try:
            await AgentCommands(host).handle(normalize_slash_input(cmd))
        except Exception as exc:
            logger.exception("dialogue command failed")
            self._emit_now(VoiceEvent(type="agent", text=str(exc), final=True))

    def decide_tool(self, tool_id: str, allow: bool) -> bool:
        """Allow or deny a tool the dialogue page is showing."""
        tool_id = tool_id.strip()
        if tool_id not in self._pending_tools:
            return False
        self._pending_tools.discard(tool_id)
        from core.security.confirmation import ConfirmationChoice, get_action_guard

        guard = get_action_guard(getattr(self.hooks, "_profile", None))
        if guard is None:
            return False
        choice = ConfirmationChoice.ALLOW_ONCE if allow else ConfirmationChoice.DENY
        return guard.resolve_confirmation(tool_id, choice)

    def offer_skill(self, payload: dict) -> None:
        """Show a skill proposal on this dialogue. Auto-applied skills are a note."""
        from core.voice.skill_notice import skill_event_args

        auto = bool(payload.get("auto_applied"))
        self._emit_now(
            VoiceEvent(
                type="skill",
                text=str(payload.get("description") or "").strip(),
                state="auto" if auto else "pending",
                tool_id=str(payload.get("proposal_id") or "").strip(),
                tool_name=str(payload.get("name") or "").strip(),
                tool_args=skill_event_args(payload),
            )
        )

    def decide_skill(self, proposal_id: str, approve: bool) -> bool:
        """Approve or reject a pending skill the dialogue page is showing."""
        proposal_id = (proposal_id or "").strip()
        if not proposal_id:
            return False
        from core.skills.decisions import decide_skill_proposal
        from core.skills.lifecycle import resolve_skill_locale
        from core.voice.skill_notice import session_profile

        profile = session_profile(self) or "default"
        try:
            result = decide_skill_proposal(
                profile,
                proposal_id,
                approve=bool(approve),
                locale=resolve_skill_locale(profile),
            )
        except Exception as exc:
            logger.warning("desktop skill decision failed", exc_info=True)
            result = {"ok": False, "message": str(exc)}
        message = str(result.get("message") or "").strip()
        if message:
            self._emit_now(
                VoiceEvent(type="skill", text=message, state="done", tool_id=proposal_id)
            )
        return bool(result.get("ok"))

    @property
    def closed(self) -> bool:
        return self._closed

    def ensure_started(self) -> None:
        """Keep the microphone loop alive across browser reconnects."""
        if self._closed:
            return
        if self._worker is not None and not self._worker.done():
            return
        self._worker = asyncio.create_task(self._loop(), name="holix-voice-session")

    def subscribe(self) -> asyncio.Queue[VoiceEvent | None]:
        with self._fanout:
            queue: asyncio.Queue[VoiceEvent | None] = asyncio.Queue()
            self._subscribers.append(queue)
            return queue

    def attach(self) -> tuple[asyncio.Queue[VoiceEvent | None], list[VoiceEvent]]:
        """Join this dialogue and take the history in the same step.

        An event cannot land in both the snapshot and the live queue.
        """
        path = self.current_workspace()
        with self._fanout:
            queue: asyncio.Queue[VoiceEvent | None] = asyncio.Queue()
            self._subscribers.append(queue)
            items = self._replay_unlocked()
        if path:
            items.append(VoiceEvent(type="cue", text=path, state="workspace"))
        recap = self._current_recap()
        if recap:
            items.append(VoiceEvent(type="cue", text=recap, state="recap"))
        self._schedule_recap()
        return queue, items

    def unsubscribe(self, queue: asyncio.Queue[VoiceEvent | None]) -> None:
        with self._fanout:
            self._subscribers = [item for item in self._subscribers if item is not queue]

    def detach(self, queue: asyncio.Queue[VoiceEvent | None]) -> None:
        """Drop one browser. The turn and its tools keep running."""
        self.unsubscribe(queue)
        self.save_story()

    def device_context(self) -> str:
        """Tell the model that this chat's files stay on the phone."""
        path = str(getattr(self, "_device_folder", "") or "").strip()
        if not path:
            return ""
        return (
            "Рабочая папка этого чата на телефоне, файлы на шлюз не копируются: "
            f"{path}. Смотреть каталог, искать, читать и записывать только через "
            "device_action action=files. op: list, search, read, write, preview, open, roots. "
            "list, read, preview и open нужен path. search нужен path и query. "
            "write нужен path и text. Файловые инструменты шлюза эту папку не видят."
        )

    def current_workspace(self) -> str:
        """Directory this dialogue is using. Empty when it is not a real folder."""
        device = str(getattr(self, "_device_folder", "") or "").strip()
        if device:
            return device
        from pathlib import Path

        profile = str(getattr(self.hooks, "_profile", "") or "").strip()
        conversation = (self.conversation_id or "").strip()
        pinned = ""
        if profile and conversation:
            try:
                from core.sdd.change_workspace import overlay_workspace_root

                pinned = str(overlay_workspace_root(profile, conversation) or "")
            except Exception:
                logger.debug("dialogue workspace lookup failed", exc_info=True)
        raw = pinned
        if not raw:
            agent = getattr(self.hooks, "_agent", None)
            config = getattr(agent, "config", None)
            raw = str(getattr(config, "workspace_root", "") or "") if config is not None else ""
        if not raw:
            return ""
        try:
            path = Path(raw).expanduser()
        except (OSError, RuntimeError, ValueError):
            return ""
        if not path.is_dir():
            return ""
        try:
            return str(path.resolve())
        except (OSError, RuntimeError, ValueError):
            return str(path)

    def announce_workspace(self) -> str:
        """Tell the open chat which directory to show. Not a transcript line."""
        path = self.current_workspace()
        if not path or self._closed:
            return path
        self._emit_now(
            VoiceEvent(type="cue", text=path, state="workspace"),
            remember=False,
        )
        return path

    def _current_recap(self) -> str:
        """Saved sentence for this chat. Empty until one has been written."""
        if self._recap:
            return self._recap
        from core.runtime.session_recap import cached_recap

        profile = str(getattr(self.hooks, "_profile", "") or "default")
        text = cached_recap(profile, self.conversation_id)
        if text:
            self._recap = text
        return text

    def _schedule_recap(self) -> None:
        task = getattr(self, "_recap_task", None)
        if task is not None and not task.done():
            return
        try:
            self._recap_task = asyncio.get_running_loop().create_task(self._refresh_recap())
        except RuntimeError:
            pass

    async def _refresh_recap(self) -> None:
        """One sentence about this chat. It is a footnote, not a transcript line."""
        agent = getattr(self.hooks, "_agent", None)
        if agent is None or self._closed:
            return
        cid = self.conversation_id
        try:
            history = await agent.get_conversation_history(cid, limit=24)
        except Exception:
            return
        from core.runtime.session_recap import recap_for_messages

        profile = str(getattr(self.hooks, "_profile", "") or "default")
        text = await recap_for_messages(
            getattr(agent, "client", None),
            str(getattr(agent, "model", "") or ""),
            history,
            profile=profile,
            conversation_id=cid,
        )
        if not text or self._closed or self.conversation_id != cid or text == self._recap:
            return
        self._recap = text
        self._emit_now(VoiceEvent(type="cue", text=text, state="recap"), remember=False)

    def replay(self) -> list[VoiceEvent]:
        """Chat, pictures, and a tool that is still waiting for this user."""
        path = self.current_workspace()
        with self._fanout:
            items = self._replay_unlocked()
        if path:
            items.append(VoiceEvent(type="cue", text=path, state="workspace"))
        recap = self._current_recap()
        if recap:
            items.append(VoiceEvent(type="cue", text=recap, state="recap"))
        return items

    def _replay_unlocked(self) -> list[VoiceEvent]:
        """Chat and a waiting tool. Old thinking states stay out of the replay."""
        items = [VoiceEvent(type="replay")]
        mode = ""
        for event in self._story:
            if event.type in {"transcript", "agent", "media", "ask"}:
                items.append(event)
            elif event.type == "cue" and event.state == "tool":
                items.append(event)
            elif event.type == "cue" and event.state == "mode" and event.text:
                mode = event.text
        for tool_id in list(self._pending_tools):
            event = self._tool_events.get(tool_id)
            if event is not None:
                items.append(event)
        items.append(VoiceEvent(type="replay", final=True))
        if mode:
            items.append(VoiceEvent(type="cue", text=mode, state="mode"))
        items.append(VoiceEvent(type="state", state=self.state or "listening"))
        return items

    def load_story(self) -> None:
        path = self._story_path
        if path is None or not getattr(path, "is_file", lambda: False)():
            return
        try:
            rows = __import__("json").loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(rows, list):
            return
        for row in rows:
            if not isinstance(row, dict):
                continue
            kind = str(row.get("type") or "")
            if kind == "cue" and str(row.get("state") or "") != "tool":
                continue
            if kind not in {"transcript", "agent", "media", "ask", "cue"}:
                continue
            self._append_story(
                VoiceEvent(
                    type=kind,
                    text=str(row.get("text") or ""),
                    final=bool(row.get("final")),
                    state=str(row.get("state") or ""),
                    tool_id=str(row.get("id") or ""),
                    tool_name=str(row.get("name") or ""),
                    tool_args=str(row.get("args") or ""),
                    speaker=str(row.get("speaker") or ""),
                )
            )

    def save_story(self) -> None:
        path = self._story_path
        if path is None:
            return
        rows = []
        for event in self._story:
            tool_cue = event.type == "cue" and event.state == "tool"
            if event.type not in {"transcript", "agent", "media", "ask"} and not tool_cue:
                continue
            row = {
                "type": event.type,
                "text": event.text,
                "final": event.final,
                "state": event.state,
                "name": event.tool_name,
            }
            if event.type == "ask" or tool_cue:
                row["args"] = event.tool_args
            if event.type == "ask":
                row["id"] = event.tool_id
            if event.speaker:
                row["speaker"] = event.speaker
            rows.append(row)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(".tmp")
            temporary.write_text(
                __import__("json").dumps(rows[-200:], ensure_ascii=False),
                encoding="utf-8",
            )
            temporary.replace(path)
        except OSError:
            logger.debug("Could not save the voice dialogue", exc_info=True)

    def _pin_dialogue_workspace(self, conversation_id: str) -> None:
        """Same pin the TUI uses, without importing the CLI package."""
        from pathlib import Path

        from core.plugins.hooks import host_bridge_hooks
        from core.sdd.change_workspace import bind_active_project, drop_active_change

        profile = str(getattr(self.hooks, "_profile", "default") or "default").strip() or "default"
        agent = getattr(self.hooks, "_agent", None)
        cfg = getattr(agent, "config", None)
        raw_root = getattr(cfg, "workspace_root", None) if cfg is not None else None
        root = None
        if raw_root:
            try:
                path = Path(raw_root).expanduser().resolve()
            except (OSError, RuntimeError, ValueError):
                path = None
            if path is not None and path.is_dir():
                root = path
        drop_active_change(profile, conversation_id)
        pin = host_bridge_hooks.pin_conversation_workspace
        if pin is not None:
            try:
                out = pin(
                    profile=profile,
                    conversation_id=conversation_id,
                    project_id="",
                    workspace_root=root or Path.cwd(),
                    projects_svc=None,
                )
                if isinstance(out, dict) and out.get("ok"):
                    return
            except Exception:
                logger.debug("dialogue workspace hook failed", exc_info=True)
        if root is not None:
            bind_active_project(profile, conversation_id, root, project=".")

    def begin_conversation(self, new_id: str, *, announce: bool = True) -> str:
        """Start a real agent session. Clearing the chat is not enough."""
        import re
        import time

        raw = re.sub(r"[^A-Za-z0-9._:-]+", "-", (new_id or "").strip()).strip("-")[:80]
        if not raw:
            raw = f"voice-{int(time.time())}"
        if raw == self.conversation_id:
            return raw
        self.save_story()
        self._cancel.set()
        if self._turn is not None and not self._turn.done():
            self._turn.cancel()
        self._cancel = asyncio.Event()
        self.conversation_id = raw
        self._tools_running = 0
        with self._fanout:
            self._story.clear()
            self._pending_tools.clear()
            self._pending_plans.clear()
            self._tool_events.clear()
        owner = self._story_owner
        if owner is not None:
            from core.voice.rooms import story_path

            self._story_path = story_path(owner[0], owner[1], raw)
            self.load_story()
        try:
            self._pin_dialogue_workspace(raw)
        except Exception:
            logger.debug("Could not pin the new dialogue", exc_info=True)
        if announce:
            for event in self.replay():
                self._emit_now(event, remember=False)
        self._emit_now(VoiceEvent(type="cue", text=raw, state="session"))
        self.state = "listening"
        self._emit_now(VoiceEvent(type="state", state="listening"))
        return raw

    def discard_story(self) -> None:
        """Erase the saved dialogue. The next connection starts empty."""
        with self._fanout:
            self._story.clear()
        path = self._story_path
        self.close()
        if path is None:
            return
        try:
            path.unlink(missing_ok=True)
        except OSError:
            logger.debug("Could not remove the voice dialogue", exc_info=True)

    def close(self) -> None:
        with self._fanout:
            if self._closed:
                return
            self._closed = True
            subscribers = list(self._subscribers)
            self._subscribers.clear()
        self._unwatch_media()
        self._unwatch_tools()
        try:
            from core.voice.skill_notice import unbind_session

            unbind_session(self)
        except Exception:
            logger.debug("skill notice unbind failed", exc_info=True)
        self._deny_pending_tools()
        if self._stop_listen is not None and not self._stop_listen.done():
            self._stop_listen.cancel()
        self._cancel.set()
        if self._turn is not None and not self._turn.done():
            self._turn.cancel()
        self._fail_devices("Диалог закрыт.")
        self.save_story()
        for queue in subscribers:
            queue.put_nowait(None)
        self._audio.put_nowait(None)
        self._events.put_nowait(None)

    def pin_workspace(self, raw: str, *, phone: bool = False) -> str:
        """Use this directory for the current dialogue.

        A phone folder is not a directory on the gateway. The files stay on
        the phone, and the model reaches them through ``device_action``.
        """
        from pathlib import Path

        from core.sdd.change_workspace import bind_active_project

        text = (raw or "").strip()
        if not text:
            return ""
        if phone:
            self._device_folder = text
            try:
                self._pin_dialogue_workspace(self.conversation_id)
            except Exception:
                logger.debug("phone workspace host pin failed", exc_info=True)
            self.announce_workspace()
            return text
        self._device_folder = ""
        try:
            root = Path(text).expanduser().resolve()
        except (OSError, RuntimeError, ValueError):
            return ""
        if not root.is_dir():
            return ""
        profile = (
            str(getattr(self.hooks, "_profile", "dialogue") or "dialogue").strip() or "dialogue"
        )
        bind_active_project(
            profile,
            self.conversation_id,
            root,
            project=".",
            locked=True,
            force=True,
            replace_worktree=True,
        )
        bound = str(root)
        self.announce_workspace()
        return bound

    def decide_ask(self, request_id: str, text: str) -> bool:
        """Return the desktop answer for an ask_user form."""
        request_id = (request_id or "").strip()
        if not request_id:
            return False
        agent = getattr(self.hooks, "_agent", None)
        bridge = getattr(getattr(agent, "subagents", None), "interactions", None)
        if bridge is None or not hasattr(bridge, "resolve_question"):
            return False
        answered = bool(bridge.resolve_question(request_id, text))
        if answered:
            self._finish_ask(request_id, text)
        return answered

    def _watch_tools(self) -> None:
        agent = getattr(self.hooks, "_agent", None)
        bus = getattr(agent, "events", None)
        if bus is None or not hasattr(bus, "subscribe"):
            return

        def on_event(event: object) -> None:
            from core.agent_events import TodoListUpdatedEvent
            from core.plan_review.review_events import PlanReviewRequestEvent
            from core.security.confirmation_events import ConfirmationRequestEvent
            from core.subagents.interaction_events import SubAgentQuestionEvent

            self._show_result_media(event)
            if isinstance(event, SubAgentQuestionEvent):
                cid = (event.conversation_id or "").strip()
                if cid and cid not in {"default", self.conversation_id}:
                    return
                import json

                self._emit_now(
                    VoiceEvent(
                        type="ask",
                        text=(event.question or "").strip(),
                        tool_id=(event.request_id or "").strip(),
                        tool_name="ask_user",
                        tool_args=json.dumps(
                            {
                                "reason": event.context or "",
                                "questions": list(event.questions or []),
                            },
                            ensure_ascii=False,
                        ),
                    )
                )
                return
            if isinstance(event, TodoListUpdatedEvent):
                if event.conversation_id and event.conversation_id != self.conversation_id:
                    return
                import json

                from core.runtime.todo_list import format_todo_summary, items_as_dicts

                rows = items_as_dicts(event.todos)
                self._emit_now(
                    VoiceEvent(
                        type="cue",
                        text=format_todo_summary(rows) or "cleared",
                        state="todo",
                        tool_args=json.dumps(rows, ensure_ascii=False),
                    )
                )
                return
            if isinstance(event, PlanReviewRequestEvent):
                if not getattr(self.hooks, "confirm_tools", False):
                    return
                # A parallel tab must not get another conversation's approval card.
                if event.conversation_id and event.conversation_id != self.conversation_id:
                    return
                review_id = (event.review_id or "").strip()
                if review_id:
                    self._pending_plans.add(review_id)
                body = (event.rendered_markdown or event.reasoning or "").strip()
                self._emit_now(
                    VoiceEvent(
                        type="plan",
                        text=body,
                        tool_id=review_id,
                        tool_name=(event.phase or "approval").strip() or "approval",
                        tool_args=str(event.step_count or 0),
                    )
                )
                return
            if not isinstance(event, ConfirmationRequestEvent):
                return
            if not getattr(self.hooks, "confirm_tools", False):
                return
            if event.conversation_id != self.conversation_id:
                return
            if not (event.metadata or {}).get("voice_ui"):
                return
            self._pending_tools.add(event.confirmation_id)
            self._emit_now(
                VoiceEvent(
                    type="tool",
                    text=(event.reason or "").strip(),
                    tool_id=event.confirmation_id,
                    tool_name=(event.tool_name or "tool").strip() or "tool",
                    tool_args=_tool_args_preview(event.arguments),
                )
            )

        self._tool_listener = on_event
        bus.subscribe(on_event)

    def _watch_media(self) -> None:
        """Show files and report status when a background task of this chat runs."""
        from core.runtime.agent_tasks import (
            register_agent_task_listener,
            register_agent_task_start_listener,
        )

        def on_task(task: object) -> None:
            self._show_task_media(task)
            self._report_finished_task(task)

        def on_start(task: object) -> None:
            self._note_task_started(task)

        self._media_listener = on_task
        self._task_start_listener = on_start
        register_agent_task_listener(on_task)
        register_agent_task_start_listener(on_start)

    def _unwatch_media(self) -> None:
        listener = self._media_listener
        starter = self._task_start_listener
        self._media_listener = None
        self._task_start_listener = None
        if listener is not None:
            from core.runtime.agent_tasks import unregister_agent_task_listener

            unregister_agent_task_listener(listener)
        if starter is not None:
            from core.runtime.agent_tasks import unregister_agent_task_start_listener

            unregister_agent_task_start_listener(starter)

    def _task_is_ours(self, task: object) -> bool:
        if self._closed:
            return False
        profile = str(getattr(self.hooks, "_profile", "") or "")
        if str(getattr(task, "profile", "") or "") != profile:
            return False
        return str(getattr(task, "conversation_id", "") or "") == self.conversation_id

    def _note_task_started(self, task: object) -> None:
        if not self._task_is_ours(task):
            return
        label = str(getattr(task, "description", "") or getattr(task, "task_id", "") or "задача")
        self._emit_now(VoiceEvent(type="trace", text=f"Задача выполняется: {label}"))

    def _report_finished_task(self, task: object) -> None:
        """Tell this chat when its background job finishes, and wake the agent."""
        if not self._task_is_ours(task):
            return
        task_id = str(getattr(task, "task_id", "") or "")
        if task_id and task_id in self._reported_tasks:
            return
        if task_id:
            self._reported_tasks.add(task_id)
        status = str(getattr(task, "status", "") or "")
        code = getattr(task, "exit_code", None)
        label = str(getattr(task, "description", "") or task_id or "задача")
        output = str(getattr(task, "output", "") or "")
        failed = _task_failed(status, code, output)
        line = _task_status_line(label, status=status, code=code, output=output, failed=failed)
        self._emit_now(VoiceEvent(type="trace", text=line))
        if not _task_needs_agent(status=status, code=code, output=output, failed=failed):
            return
        from core.runtime.agent_tasks import format_agent_task_wakeup

        text = format_agent_task_wakeup(task)  # type: ignore[arg-type]
        if failed:
            text += (
                "\n\nThe job failed. Tell the user what went wrong in one or two sentences, "
                "then fix the cause and continue the request. "
                "Do not repeat the same broken command unchanged."
            )
        elif _shown_media_file(output):
            text += (
                "\n\nThe image or video is already in the chat. "
                "Do not call generate_image or generate_video again for this same prompt. "
                "Continue whatever the user still asked for after this file. "
                "If nothing remains, reply in one short sentence and stop."
            )
        if task_id:
            _announced_task_ids.add(task_id)
        busy = self._turn is not None and not self._turn.done()
        if busy:
            self._task_reports.append((text, line))
            return
        self.submit_text(text, echo=False)

    def _schedule_task_reports(self) -> None:
        if not self._task_reports or self._closed:
            return

        async def _later() -> None:
            await asyncio.sleep(0)
            if self._closed or not self._task_reports:
                return
            if self._turn is not None and not self._turn.done():
                return
            text, _line = self._task_reports.pop(0)
            self.submit_text(text, echo=False)

        try:
            asyncio.get_running_loop().create_task(_later())
        except RuntimeError:
            logger.debug("No loop for a finished background task", exc_info=True)

    async def _catch_up_background_tasks(self) -> None:
        """A chat that reconnects still hears a job that fell while nobody was watching."""
        await asyncio.sleep(0)
        if self._closed:
            return
        profile = str(getattr(self.hooks, "_profile", "") or "")
        if not profile:
            return
        try:
            rows = _chat_tasks(profile, self.conversation_id)
        except Exception:
            logger.debug("Could not read background tasks for this chat", exc_info=True)
            return
        for task in rows:
            if str(getattr(task, "status", "") or "") == "running":
                self._note_task_started(task)
        latest = _newest_recent_failure(rows, now=time.time())
        if latest is None:
            return
        task_id = str(getattr(latest, "task_id", "") or "")
        if task_id and task_id in _announced_task_ids:
            return
        self._report_finished_task(latest)

    def _show_task_media(self, task: object) -> None:
        if not self._task_is_ours(task):
            return
        self._show_saved(str(getattr(task, "output", "") or ""))

    def _show_result_media(self, event: object) -> None:
        """Show an image or video named by a tool result or the final reply."""
        if self._closed:
            return
        try:
            from core.agent_events import (
                FinalResponseEvent,
                ToolCallResultEvent,
                ToolCodeDispatchResultEvent,
            )

            cid = str(getattr(event, "conversation_id", "") or "")
            if cid != self.conversation_id:
                return
            if isinstance(event, (ToolCallResultEvent, ToolCodeDispatchResultEvent)):
                self._show_saved(str(getattr(event, "result", "") or ""))
            elif isinstance(event, FinalResponseEvent):
                self._show_saved(event.content or "")
        except Exception:
            logger.exception("Voice session could not show a media file")

    def _show_saved(self, body: str) -> None:
        from pathlib import Path

        from core.voice.media_shelf import named_media, shelf

        root = self._media_root()
        base = root if isinstance(root, Path) else None
        for path in named_media(body):
            published = shelf.publish(path, root=base)
            if published is None:
                continue
            token, kind = published
            if token in self._shown_media:
                continue
            self._shown_media.add(token)
            self._emit_now(
                VoiceEvent(
                    type="media",
                    text=token,
                    state=kind,
                    tool_name=path.name,
                )
            )

    def _media_root(self) -> object:
        agent = getattr(self.hooks, "_agent", None)
        config = getattr(agent, "config", None)
        root = getattr(config, "workspace_root", None) if config is not None else None
        if not root:
            return None
        from pathlib import Path

        return Path(str(root))

    def _unwatch_tools(self) -> None:
        listener = self._tool_listener
        self._tool_listener = None
        if listener is None:
            return
        agent = getattr(self.hooks, "_agent", None)
        bus = getattr(agent, "events", None)
        if bus is not None and hasattr(bus, "unsubscribe"):
            bus.unsubscribe(listener)

    def _deny_pending_tools(self) -> None:
        ids = list(self._pending_tools)
        self._pending_tools.clear()
        if not ids:
            return
        from core.security.confirmation import ConfirmationChoice, get_action_guard

        guard = get_action_guard(getattr(self.hooks, "_profile", None))
        if guard is None:
            return
        for tool_id in ids:
            guard.resolve_confirmation(tool_id, ConfirmationChoice.DENY)

    def _playing(self) -> bool:
        """True while a clip already sent to the caller is still sounding."""
        return time.monotonic() < self._audible_until

    def _mark_audible(self, pcm: bytes) -> None:
        if not pcm or self.output_rate <= 0:
            return
        seconds = len(pcm) / (2 * self.output_rate)
        now = time.monotonic()
        self._audible_until = max(self._audible_until, now) + seconds

    async def interrupt(self) -> None:
        """Stop the current turn. The button is explicit, including during a tool."""
        self._audible_until = 0.0
        await self._barge(reset_detector=True)

    async def request_device(self, action: str, args: dict[str, str] | None = None) -> str:
        """Ask the connected Holix app to use the phone or the Mac."""
        import json
        import uuid

        if self._closed:
            return "Диалог уже закрыт."
        with self._fanout:
            connected = bool(self._subscribers) or self._event_consumers > 0
        if not connected:
            return "Приложение диалога не подключено."
        request_id = uuid.uuid4().hex[:12]
        future: asyncio.Future[str] = asyncio.get_running_loop().create_future()
        self._device_wait[request_id] = future
        await self._emit(
            VoiceEvent(
                type="device",
                text=action,
                tool_id=request_id,
                tool_args=json.dumps(args or {}, ensure_ascii=False),
            )
        )
        op = str((args or {}).get("op") or "")
        if action in {"mail", "calendar"} or (action == "files" and op == "search"):
            wait = 120.0
        else:
            wait = 45.0
        try:
            return await asyncio.wait_for(future, timeout=wait)
        except TimeoutError:
            return "Устройство не ответило."
        finally:
            self._device_wait.pop(request_id, None)

    def resolve_device(self, request_id: str, ok: bool, text: str) -> None:
        """Finish a device request with the app's answer."""
        future = self._device_wait.get(request_id.strip())
        if future is None or future.done():
            return
        cleaned = (text or "").strip()[:4000]
        if ok:
            future.set_result(cleaned or "Готово.")
        else:
            future.set_result(cleaned or "Устройство отказало.")

    def _fail_devices(self, text: str) -> None:
        waiting = list(self._device_wait.values())
        self._device_wait.clear()
        for future in waiting:
            if not future.done():
                future.set_result(text)

    async def events(self) -> AsyncIterator[VoiceEvent]:
        """One phone call. The browser uses subscribe and stays open on refresh."""
        self._event_consumers += 1
        self.ensure_started()
        try:
            while True:
                event = await self._events.get()
                if event is None:
                    break
                yield event
        finally:
            self._event_consumers -= 1
            worker = self._worker
            self.close()
            if worker is not None and not worker.done():
                worker.cancel()
                try:
                    await worker
                except asyncio.CancelledError:
                    pass

    def _append_story(self, event: VoiceEvent) -> None:
        """Keep one bubble per reply. Spoken pieces of the same answer join."""
        if (
            event.type == "agent"
            and self._story
            and self._story[-1].type == "agent"
            and not self._story[-1].final
            and (self._story[-1].speaker or "") == (event.speaker or "")
        ):
            previous = self._story[-1]
            self._story[-1] = VoiceEvent(
                type="agent",
                text=previous.text + event.text,
                final=event.final,
                speaker=previous.speaker or event.speaker,
            )
            return
        self._story.append(event)
        if len(self._story) > 400:
            self._story = self._story[-400:]

    def _finish_ask(self, request_id: str, answer: str) -> None:
        """Keep the question in the transcript and record the reply on it."""
        import json

        request_id = (request_id or "").strip()
        if not request_id:
            return
        with self._fanout:
            for index, event in enumerate(self._story):
                if event.type != "ask" or event.tool_id != request_id:
                    continue
                payload: dict = {}
                try:
                    parsed = json.loads(event.tool_args or "{}")
                    if isinstance(parsed, dict):
                        payload = parsed
                except ValueError:
                    payload = {}
                payload["answer"] = answer
                self._story[index] = VoiceEvent(
                    type="ask",
                    text=event.text,
                    final=True,
                    state="done",
                    tool_id=event.tool_id,
                    tool_name=event.tool_name or "ask_user",
                    tool_args=json.dumps(payload, ensure_ascii=False),
                )
                break
        self.save_story()

    def _remember(self, event: VoiceEvent) -> None:
        if event.type == "tool" and event.tool_id:
            self._tool_events[event.tool_id] = event
            return
        if event.type == "ask" and event.tool_id:
            for index, previous in enumerate(self._story):
                if previous.type == "ask" and previous.tool_id == event.tool_id:
                    self._story[index] = event
                    self.save_story()
                    return
            self._append_story(event)
            self.save_story()
            return
        if event.type not in {"transcript", "agent", "media", "cue"}:
            return
        self._append_story(event)
        tool_cue = event.type == "cue" and event.state == "tool"
        if (
            event.type in {"transcript", "media"}
            or (event.type == "agent" and event.final)
            or tool_cue
        ):
            self.save_story()

    def _emit_now(self, event: VoiceEvent, *, remember: bool = True) -> None:
        with self._fanout:
            if self._closed:
                return
            if remember:
                self._remember(event)
            subscribers = list(self._subscribers)
            # A phone call reads ``_events``. A browser reads its own queue.
            # Audio for a tab that is gone is dropped: the story keeps the words.
            mirror = bool(self._event_consumers) or (
                not subscribers and event.type not in {"audio", "level"}
            )
        for queue in subscribers:
            queue.put_nowait(event)
        if mirror:
            self._events.put_nowait(event)

    async def _emit(self, event: VoiceEvent) -> None:
        self._emit_now(event)

    def _arm_tool(self, cue: VoiceCue) -> None:
        """Count tools that are actually running. Voice cannot cut those."""
        if cue.kind != "tool":
            return
        if cue.value == "run":
            self._tools_running += 1
        elif cue.value == "done":
            self._tools_running = max(0, self._tools_running - 1)

    async def _barge(self, *, reset_detector: bool) -> None:
        self._tools_running = 0
        self._cancel.set()
        self._deny_pending_tools()
        if self._turn is not None and not self._turn.done():
            self._turn.cancel()
        self._cancel = asyncio.Event()
        if reset_detector:
            self.detector.reset()
        self._audible_until = 0.0
        self.state = "listening"
        await self._emit(VoiceEvent(type="barge_in"))
        await self._emit(VoiceEvent(type="state", state="listening"))

    def _listen_for_stop(self, pcm: bytes) -> None:
        """Transcribe a phrase said during a tool and cancel on a stop word."""
        if len(pcm) > self.sample_rate * 2 * 4:
            return
        turn = self._turn
        if turn is None or turn.done():
            return
        if self._stop_listen is not None and not self._stop_listen.done():
            self._stop_listen.cancel()
        self._stop_listen = asyncio.create_task(
            self._stop_listen_body(pcm, turn),
            name="holix-voice-stop",
        )

    async def _caller_allowed(self, pcm: bytes) -> bool:
        speaker = self.speaker
        if speaker is None or not speaker.enrolled():
            return True
        try:
            return await asyncio.to_thread(speaker.accepts, pcm, self.sample_rate)
        except Exception:
            logger.debug("speaker check failed", exc_info=True)
            return False

    async def _reject_voice(self) -> None:
        """Tell the page the voice is not the remembered one. Leave a live turn alone."""
        busy = self._turn is not None and not self._turn.done()
        if not busy:
            self.state = "listening"
            await self._emit(VoiceEvent(type="state", state="listening"))
        await self._emit(VoiceEvent(type="trace", text=_STRANGER))

    async def _stop_listen_body(self, pcm: bytes, turn: asyncio.Task[None]) -> None:
        if not await self._caller_allowed(pcm):
            if self._closed or self._turn is not turn or turn.done():
                return
            await self._reject_voice()
            return
        try:
            text = (await self.hooks.transcribe(pcm, self.sample_rate)).strip()
        except Exception:
            logger.debug("Stop phrase was not transcribed", exc_info=True)
            return
        if self._closed or self._turn is not turn or turn.done():
            return
        from core.voice.stop import is_stop_command

        if not is_stop_command(text):
            return
        logger.info("voice stop command")
        await self._barge(reset_detector=True)

    def _begin_turn(
        self,
        pcm: bytes,
        *,
        text: str | None = None,
        shown: str = "",
        run_agent: str | None = None,
        echo: bool = True,
    ) -> None:
        self._cancel.set()
        if self._turn is not None and not self._turn.done():
            self._turn.cancel()
        self._cancel = asyncio.Event()
        cancel = self._cancel
        # Voice turns have no payload: fall back to the agent bound to the dialogue.
        agent_name = self.run_agent if run_agent is None else run_agent
        self._turn = asyncio.create_task(
            self._turn_body(
                pcm,
                cancel,
                text=text,
                shown=shown,
                run_agent=agent_name,
                echo=echo,
            ),
            name="holix-voice-turn",
        )

    async def _loop(self) -> None:
        await self._emit(VoiceEvent(type="state", state="listening"))
        while not self._closed:
            try:
                pcm = await asyncio.wait_for(self._audio.get(), timeout=3.5)
            except TimeoutError:
                if self._closed or not self.detector._in_speech:
                    continue
                # Only a long gap means the phone really stopped. A short stall
                # used to close the phrase after the first words.
                pcm = bytes(self.sample_rate * 2 * 1300 // 1000)
            if pcm is None or self._closed:
                break
            # A real voice cuts the agent while it thinks or speaks.
            # The only hold is a tool that is still running: then only a
            # stop word cancels. Room noise never counts as a voice.
            turn_busy = self._turn is not None and not self._turn.done()
            if self._tools_running > 0:
                self._hold_mic = True
                for kind, utterance in self.detector.feed(pcm, interrupt=True):
                    if kind == "end" and utterance:
                        self._listen_for_stop(utterance)
            elif self._playing() or self.state == "speaking" or turn_busy:
                # The open microphone keeps sending after the phrase, and the
                # loudspeaker comes back into it. Neither one may cancel the
                # reply, or the caller hears silence.
                self.detector.reset()
            else:
                self._hold_mic = False
                for kind, utterance in self.detector.feed(pcm, interrupt=False):
                    if kind == "start":
                        self.state = "hearing"
                        logger.info("voice speech start rms=%.0f", self.detector.last_rms)
                        await self._emit(VoiceEvent(type="state", state="hearing"))
                    elif kind == "end" and utterance:
                        logger.info("voice utterance bytes=%s", len(utterance))
                        if not await self._caller_allowed(utterance):
                            await self._reject_voice()
                            continue
                        self._begin_turn(utterance)
            self._level_frames += 1
            if self._level_frames >= 5:
                self._level_frames = 0
                await self._emit(VoiceEvent(type="level", text=str(int(self.detector.last_rms))))
        self._events.put_nowait(None)

    async def _play_reply(
        self,
        text: str,
        cancel: asyncio.Event,
        *,
        run_agent: str = "",
        prefix: str = "",
        speaker: str = "",
    ) -> bool:
        """Stream one agent reply. True means the turn was cancelled."""
        from core.voice.speech import plain_speech, split_for_voice

        pending = ""
        prefixed = not prefix
        # Keep the historical three-argument call unless an agent is bound:
        # host-provided hook implementations may not know the new keyword.
        if run_agent:
            deltas = self.hooks.reply(text, self.conversation_id, cancel, run_agent=run_agent)
        else:
            deltas = self.hooks.reply(text, self.conversation_id, cancel)
        async for delta in deltas:
            if cancel.is_set() or self._closed:
                return True
            if isinstance(delta, VoiceCue):
                self._arm_tool(delta)
                await self._emit(
                    VoiceEvent(
                        type="cue",
                        text=delta.value,
                        state=delta.kind,
                        tool_name=delta.name,
                        tool_args=delta.detail,
                    )
                )
                continue
            if isinstance(delta, VoiceNote):
                note = delta.text.strip()
                if note:
                    await self._emit(VoiceEvent(type="trace", text=note))
                continue
            pending += delta
            display, speech, pending = split_for_voice(pending)
            while display and not cancel.is_set():
                if not prefixed:
                    display = prefix + display
                    prefixed = True
                await self._emit(
                    VoiceEvent(type="agent", text=display, final=False, speaker=speaker)
                )
                if speech:
                    await self._speak(speech, cancel)
                display, speech, pending = split_for_voice(pending)
        if cancel.is_set() or self._closed:
            return True
        if pending.strip():
            chunk = pending if prefixed else prefix + pending
            prefixed = True
            await self._emit(VoiceEvent(type="agent", text=chunk, final=False, speaker=speaker))
            speech = plain_speech(pending)
            if speech:
                await self._speak(speech, cancel)
        elif prefix and not prefixed:
            await self._emit(
                VoiceEvent(type="agent", text=prefix.rstrip(), final=False, speaker=speaker)
            )
        if cancel.is_set() or self._closed:
            return True
        await self._emit(VoiceEvent(type="agent", text="", final=True, speaker=speaker))
        return False

    def _pin_bot_chat(self, conversation_id: str) -> None:
        """Use this bot's folder for the private chat. Empty falls back to the profile."""
        from core.bots.chat import bot_id_from_chat
        from core.bots.store import BotStore, bot_folder

        profile = str(getattr(self.hooks, "_profile", "default") or "default").strip() or "default"
        bot = BotStore(profile).get(bot_id_from_chat(conversation_id))
        if bot is None:
            return
        folder = bot_folder(bot)
        if folder:
            self.pin_workspace(folder)
            return
        try:
            self._pin_dialogue_workspace(conversation_id)
            self.announce_workspace()
        except Exception:
            logger.debug("bot workspace pin failed", exc_info=True)

    async def _turn_bot_group(self, text: str, cancel: asyncio.Event) -> None:
        """Each bot in the group answers in its own bubble. The main agent does not."""
        from core.bots.chat import group_from_chat, group_reply_prompts
        from core.bots.store import BotStore

        profile = str(getattr(self.hooks, "_profile", "default") or "default").strip() or "default"
        label = group_from_chat(self.conversation_id)
        shared, phone = BotStore(profile).group_workspace_info(label)
        prompts = group_reply_prompts(profile, label, text)
        if not prompts:
            members = [
                row for row in BotStore(profile).list_bots() if str(row.get("group") or "") == label
            ]
            note = (
                "Напишите имя бота, и он возьмётся за работу."
                if members
                else "В этой группе пока нет ботов."
            )
            await self._emit(VoiceEvent(type="agent", text=note, final=True))
        else:
            for name, prompt, folder, agent in prompts:
                if cancel.is_set() or self._closed:
                    return
                if shared and phone:
                    self.pin_workspace(shared, phone=True)
                elif folder:
                    self.pin_workspace(folder)
                else:
                    try:
                        self._pin_dialogue_workspace(self.conversation_id)
                    except Exception:
                        logger.debug("group workspace pin failed", exc_info=True)
                try:
                    stopped = await self._play_reply(prompt, cancel, speaker=name, run_agent=agent)
                except Exception as exc:
                    logger.exception("group bot reply failed")
                    await self._emit(
                        VoiceEvent(type="agent", text=str(exc), final=True, speaker=name)
                    )
                    continue
                if stopped:
                    return
        if cancel.is_set() or self._closed:
            return
        self.detector.reset()
        self.state = "listening"
        await self._emit(VoiceEvent(type="state", state="listening"))

    async def _turn_body(
        self,
        pcm: bytes,
        cancel: asyncio.Event,
        *,
        text: str | None = None,
        shown: str = "",
        run_agent: str = "",
        echo: bool = True,
    ) -> None:
        from core.voice.session_scope import bind_voice_session, reset_voice_session

        scope = bind_voice_session(self)
        try:
            self.state = "thinking"
            await self._emit(VoiceEvent(type="state", state="thinking"))
            if text is None:
                await self._emit(VoiceEvent(type="trace", text="Распознаю речь…"))
                text = (await self.hooks.transcribe(pcm, self.sample_rate)).strip()
            if cancel.is_set() or self._closed:
                return
            if not text:
                await self._emit(
                    VoiceEvent(type="trace", text="Речь не разобрал. Скажите ещё раз, чуть громче.")
                )
                self.state = "listening"
                await self._emit(VoiceEvent(type="state", state="listening"))
                return
            if echo:
                await self._emit(VoiceEvent(type="transcript", text=(shown or text), final=True))
            note = self.device_context()
            if note:
                text = note + "\n\n" + text
            from core.bots.chat import direct_prompt, is_bot_chat, is_group_chat

            if is_group_chat(self.conversation_id):
                await self._turn_bot_group(text, cancel)
                return
            if is_bot_chat(self.conversation_id):
                self._pin_bot_chat(self.conversation_id)
                if not str(run_agent or "").strip():
                    from core.bots.chat import bot_id_from_chat
                    from core.bots.store import BotStore, bot_agent

                    profile = str(getattr(self.hooks, "_profile", "default") or "default")
                    run_agent = bot_agent(
                        BotStore(profile).get(bot_id_from_chat(self.conversation_id))
                    )
                wrapped = direct_prompt(
                    str(getattr(self.hooks, "_profile", "default") or "default"),
                    self.conversation_id,
                    text,
                )
                if wrapped:
                    text = wrapped
            if await self._play_reply(text, cancel, run_agent=run_agent):
                return
            self.detector.reset()
            self.state = "listening"
            await self._emit(VoiceEvent(type="state", state="listening"))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("voice turn failed")
            if not cancel.is_set() and not self._closed:
                await self._emit(VoiceEvent(type="error", text=str(exc)))
                self.state = "listening"
                await self._emit(VoiceEvent(type="state", state="listening"))
        finally:
            reset_voice_session(scope)
            if self._turn is asyncio.current_task():
                self._tools_running = 0
                self._schedule_task_reports()
                self._schedule_recap()

    async def _speak(self, text: str, cancel: asyncio.Event) -> None:
        if self.text_only:
            return
        if not self._playing() and self.state != "thinking":
            self.state = "thinking"
            await self._emit(VoiceEvent(type="state", state="thinking"))
        async for chunk in self.hooks.synthesize(text, self.output_rate, cancel):
            if cancel.is_set() or self._closed or not chunk:
                return
            # One clip per sentence. Interrupt is allowed only after this
            # buffer is on its way to the speaker.
            if self.text_only:
                return
            self._mark_audible(chunk)
            if self.state != "speaking":
                self.state = "speaking"
                await self._emit(VoiceEvent(type="state", state="speaking"))
            await self._emit(VoiceEvent(type="audio", pcm=chunk))
