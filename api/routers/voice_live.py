"""Live voice WebSocket. The browser page lives in the voice UI extension."""

from __future__ import annotations

import json
import logging
import os

from core.voice.hooks import AgentVoiceHooks
from core.voice.live import LiveVoiceSession, VoiceEvent
from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from pydantic import BaseModel

from api.deps import verify_api_key
from config import settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1", tags=["voice"])


class MessengerBody(BaseModel):
    telegram_id: str = ""
    max_id: str = ""


class VoiceUploadBody(BaseModel):
    name: str = ""
    data: str = ""


class VoiceSettingsBody(BaseModel):
    voice: str = ""
    show_chat: bool | None = None
    model: str = ""
    api_key: str | None = None


def _profile_name(raw: str | None) -> str:
    return (raw or os.getenv("HOLIX_PROFILE") or "default").strip() or "default"


def _bot_profile() -> str:
    return (
        os.getenv("HOLIX_MESSENGER_PROFILE") or os.getenv("HOLIX_PROFILE") or "production"
    ).strip() or "production"


def _messenger_ids(platform: object, bot: str, profile: str) -> str:
    from integrations.messenger.user_profiles import load_user_profiles

    mapping = load_user_profiles(platform, bot)  # type: ignore[arg-type]
    found = [str(uid) for uid, name in sorted(mapping.items()) if name == profile]
    return ",".join(found)


def _bind_messenger(platform: object, bot: str, profile: str, raw_ids: str) -> None:
    from integrations.messenger.user_profiles import (
        load_user_profiles,
        remove_user_profile,
        set_user_profile,
    )

    wanted = [int(part) for part in raw_ids.replace(" ", "").split(",") if part.isdigit()]
    current = load_user_profiles(platform, bot)  # type: ignore[arg-type]
    for uid, name in list(current.items()):
        if name == profile and uid not in wanted:
            remove_user_profile(platform, bot, uid)  # type: ignore[arg-type]
    for uid in wanted:
        set_user_profile(platform, bot, uid, profile)  # type: ignore[arg-type]


@router.get("/voice/messengers")
async def read_messengers(
    profile: str = "",
    key_info: dict = Depends(verify_api_key),
) -> dict:
    """Telegram and MAX user ids bound to this dialogue profile."""
    from core.security.permissions import PermissionChecker
    from integrations.messenger.platforms import MAX_PLATFORM, TELEGRAM_PLATFORM

    if not PermissionChecker(key_info["permissions"]).can_read():
        raise HTTPException(status_code=403, detail="Read permission required")
    name = _profile_name(profile)
    bot = _bot_profile()
    try:
        return {
            "telegram_id": _messenger_ids(TELEGRAM_PLATFORM, bot, name),
            "max_id": _messenger_ids(MAX_PLATFORM, bot, name),
        }
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Привязку мессенджеров не прочитать") from exc


@router.put("/voice/messengers")
async def write_messengers(
    body: MessengerBody,
    profile: str = "",
    key_info: dict = Depends(verify_api_key),
) -> dict:
    """Bind this profile to Telegram and MAX user ids on the shared bot."""
    from core.security.permissions import PermissionChecker
    from integrations.messenger.platforms import MAX_PLATFORM, TELEGRAM_PLATFORM

    if (
        not PermissionChecker(key_info["permissions"]).can_execute()
        and not PermissionChecker(key_info["permissions"]).can_read()
    ):
        raise HTTPException(status_code=403, detail="Read permission required")
    name = _profile_name(profile)
    bot = _bot_profile()
    try:
        _bind_messenger(TELEGRAM_PLATFORM, bot, name, body.telegram_id)
        _bind_messenger(MAX_PLATFORM, bot, name, body.max_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Не удалось привязать мессенджер") from exc
    return {
        "telegram_id": _messenger_ids(TELEGRAM_PLATFORM, bot, name),
        "max_id": _messenger_ids(MAX_PLATFORM, bot, name),
    }


@router.post("/voice/upload")
async def upload_voice_file(
    body: VoiceUploadBody,
    profile: str = "",
    key_info: dict = Depends(verify_api_key),
) -> dict:
    """Store a chat attachment where the agent can read it."""
    import base64
    import re
    import time
    from pathlib import Path

    from core.profile.names import profile_dir_for_name
    from core.security.permissions import PermissionChecker

    if not PermissionChecker(key_info["permissions"]).can_read():
        raise HTTPException(status_code=403, detail="Read permission required")
    try:
        raw = base64.b64decode(body.data or "", validate=False)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="bad file") from exc
    if not raw or len(raw) > 12_000_000:
        raise HTTPException(status_code=413, detail="file is empty or too large")
    original = Path(body.name or "file").name
    cleaned = re.sub(r"[^A-Za-z0-9._ -]+", "_", original).strip("._ ") or "file"
    folder = profile_dir_for_name(_profile_name(profile)) / "voice_uploads"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / cleaned
    if path.exists():
        path = folder / f"{path.stem}-{int(time.time())}{path.suffix}"
    path.write_bytes(raw)
    return {"path": str(path), "name": path.name}


@router.get("/voice/settings")
async def read_voice_settings(
    profile: str = "",
    key_info: dict = Depends(verify_api_key),
) -> dict:
    """Dialogue voice and whether the chat column is open."""
    from core.security.permissions import PermissionChecker
    from core.voice.profile_settings import dialogue_settings

    if not PermissionChecker(key_info["permissions"]).can_read():
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    return dialogue_settings(_profile_name(profile))


async def _pin_running_model(request: Request, profile: str) -> None:
    """Point the loaded agent at the profile model without a process restart."""
    container = getattr(request.app.state, "dishka_container", None)
    if container is None:
        return
    from core.gateway.profile_registry import ProfileAgentRegistry
    from core.models.manager import ModelManager
    from core.profile import ProfileManager

    registry = await container.get(ProfileAgentRegistry)
    entry = registry.entry(profile)
    if entry is None:
        return
    config = ProfileManager().load_profile(profile)
    model_config = ModelManager(config).get_default_model_config()
    if model_config is None:
        return
    entry.agent.set_active_model_config(model_config, model_slot_id="main")


@router.put("/voice/settings")
async def write_voice_settings(
    body: VoiceSettingsBody,
    request: Request,
    profile: str = "",
    key_info: dict = Depends(verify_api_key),
) -> dict:
    """Save the dialogue voice and, when sent, the agent model."""
    from core.security.permissions import PermissionChecker
    from core.voice.profile_settings import save_dialogue_settings

    if not PermissionChecker(key_info["permissions"]).can_write():
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    name = _profile_name(profile)
    try:
        saved = save_dialogue_settings(
            name,
            voice=body.voice,
            show_chat=body.show_chat,
            model=body.model,
            api_key=body.api_key,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if body.model.strip():
        await _pin_running_model(request, name)
    return saved


@router.get("/voice/print")
async def read_voice_print(
    profile: str = "",
    key_info: dict = Depends(verify_api_key),
) -> dict:
    """Whether this profile already remembers one voice."""
    from core.security.permissions import PermissionChecker
    from core.voice.speaker import SpeakerLock

    if not PermissionChecker(key_info["permissions"]).can_read():
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    return {"enrolled": SpeakerLock(_profile_name(profile)).enrolled()}


@router.post("/voice/print")
async def write_voice_print(
    request: Request,
    profile: str = "",
    key_info: dict = Depends(verify_api_key),
) -> dict:
    """Remember the caller from four phrases. Recordings are not stored."""
    from core.security.permissions import PermissionChecker
    from core.voice.speaker import SpeakerLock

    if not PermissionChecker(key_info["permissions"]).can_write():
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    length = request.headers.get("content-length")
    try:
        announced = int(length) if length else 0
    except ValueError:
        announced = 0
    if announced > 2_000_000:
        raise HTTPException(status_code=413, detail="Слишком длинная запись")
    body = await request.body()
    if len(body) > 2_000_000:
        raise HTTPException(status_code=413, detail="Слишком длинная запись")
    try:
        clips = _print_clips(body)
        SpeakerLock(_profile_name(profile)).remember(clips)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"enrolled": True}


def _print_clips(body: bytes) -> list[tuple[bytes, int]]:
    """Four mono WAV clips, either one JSON list or a single WAV."""
    import base64
    import binascii

    from core.voice.pcm import wav_to_pcm

    if body.lstrip().startswith(b"{"):
        try:
            payload = json.loads(body)
        except json.JSONDecodeError as exc:
            raise ValueError("Скажите все четыре фразы") from exc
        raw = payload.get("clips") if isinstance(payload, dict) else None
        if not isinstance(raw, list):
            raise ValueError("Скажите все четыре фразы")
        clips: list[tuple[bytes, int]] = []
        for item in raw:
            if not isinstance(item, str):
                raise ValueError("Скажите фразу подольше")
            try:
                blob = base64.b64decode(item, validate=True)
            except binascii.Error as exc:
                raise ValueError("Скажите фразу подольше") from exc
            clips.append(wav_to_pcm(blob, default_rate=16000))
        return clips
    return [wav_to_pcm(body, default_rate=16000)]


@router.get("/voice/media/{token}")
async def read_voice_media(
    token: str,
    key_info: dict = Depends(verify_api_key),
) -> FileResponse:
    """One generated image or video the dialogue page is allowed to show."""
    from core.security.permissions import PermissionChecker
    from core.voice.media_shelf import media_type, shelf

    if not PermissionChecker(key_info["permissions"]).can_read():
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    path = shelf.get(token)
    if path is None:
        raise HTTPException(status_code=404, detail="Media not found")
    return FileResponse(
        path,
        media_type=media_type(path),
        content_disposition_type="inline",
    )


def _sample_rate(raw: str | None) -> int:
    try:
        rate = int(raw or "16000")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid sample_rate") from exc
    if rate < 8000 or rate > 48000:
        raise HTTPException(status_code=400, detail="sample_rate must be from 8000 to 48000")
    return rate


async def _authorized(ws: WebSocket) -> dict:
    from api.deps import _BOOTSTRAP_KEY_INFO, _validate_key

    key = (ws.query_params.get("api_key") or "").strip()
    header = ws.headers.get("authorization") or ""
    if header.lower().startswith("bearer "):
        key = header[7:].strip()
    if not key:
        alt = ws.headers.get("x-api-key")
        key = alt.strip() if alt else ""
    if not key:
        if not settings.effective_require_auth:
            return dict(_BOOTSTRAP_KEY_INFO)
        raise HTTPException(status_code=401, detail="API key required")
    return await _validate_key(key, default_limit=settings.rate_limit_rpm, request=ws)


async def session_for_profile(
    container: object,
    *,
    profile: str,
    conversation_id: str,
    sample_rate: int,
    confirm_tools: bool = False,
) -> LiveVoiceSession:
    """Live session for a gateway profile. Used by the WebSocket and by AudioSocket."""
    from core.gateway.profile_registry import ProfileAgentRegistry

    from api.di import GatewayLocks

    registry = await container.get(ProfileAgentRegistry)  # type: ignore[attr-defined]
    locks = await container.get(GatewayLocks)  # type: ignore[attr-defined]
    agent = await registry.get_agent(profile or "default")
    if not getattr(agent, "_initialized", False):
        raise HTTPException(status_code=503, detail="Agent not initialized")
    from core.voice.speaker import SpeakerLock

    return LiveVoiceSession(
        AgentVoiceHooks(
            agent,
            profile=profile or "default",
            locks=locks,
            confirm_tools=confirm_tools,
        ),
        sample_rate=sample_rate,
        output_rate=sample_rate,
        conversation_id=conversation_id or "voice",
        speaker=SpeakerLock(profile or "default"),
    )


def _user_id(key_info: dict) -> str:
    """Stable owner of the dialogue. The browser tab is not the owner."""
    if key_info.get("bootstrap") or key_info.get("id") in (None, ""):
        return "local"
    return str(key_info["id"])


async def open_voice_session(ws: WebSocket) -> tuple[LiveVoiceSession, str, str]:
    """Rejoin the dialogue for this user and profile, or start one."""
    from core.security.permissions import PermissionChecker
    from core.voice.rooms import rooms

    key_info = await _authorized(ws)
    if not PermissionChecker(key_info["permissions"]).can_read():
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    rate = _sample_rate(ws.query_params.get("sample_rate"))
    profile = (ws.query_params.get("profile") or os.getenv("HOLIX_PROFILE") or "default").strip()
    profile = profile or "default"
    user = _user_id(key_info)
    conversation = (ws.query_params.get("conversation_id") or f"voice-{profile}-{user}").strip()

    async def build() -> LiveVoiceSession:
        return await session_for_profile(
            ws.app.state.dishka_container,
            profile=profile,
            conversation_id=conversation or f"voice-{profile}-{user}",
            sample_rate=rate,
            confirm_tools=True,
        )

    last_error: Exception | None = None
    for _attempt in range(2):
        try:
            session = await rooms.acquire(profile, user, build)
        except HTTPException:
            raise
        except Exception as exc:
            last_error = exc
            rooms.drop(profile, user)
            continue
        requested = (ws.query_params.get("conversation_id") or "").strip()
        if requested and getattr(session, "conversation_id", "") != requested:
            rooms.drop(profile, user)
            if not session.closed:
                session.close()
            continue
        worker = getattr(session, "_worker", None)
        if session.closed or (worker is not None and worker.done()):
            rooms.drop(profile, user)
            last_error = RuntimeError("voice session stopped")
            continue
        logger.info(
            "voice dialogue profile=%s user=%s conversation=%s",
            profile,
            user,
            session.conversation_id,
        )
        return session, profile, user
    raise last_error or RuntimeError("voice session failed to start")


_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".heif", ".bmp"}


def _split_voice_files(raw: str) -> tuple[str, list[tuple[str, str]]]:
    marker = "Файлы для чтения:\n"
    if marker not in raw:
        return raw.strip(), []
    visible, rest = raw.split(marker, 1)
    files: list[tuple[str, str]] = []
    for line in rest.splitlines():
        if ": " not in line:
            continue
        name, path = line.split(": ", 1)
        name, path = name.strip(), path.strip()
        if name and path:
            files.append((name, path))
    return visible.strip(), files


async def _voice_prompt_with_files(
    raw: str,
    *,
    profile: str,
    conversation_id: str,
) -> tuple[str, str]:
    """Give the voice agent the same photo recognition Telegram already has."""
    visible, files = _split_voice_files(raw)
    if not files:
        return raw.strip(), raw.strip()
    from pathlib import Path

    from integrations.telegram.file_handler import describe_image

    lines = [visible or "Посмотри прикреплённое изображение и ответь."]
    lines.append("")
    lines.append("## Вложения из голосового чата (уже сохранены)")
    lines.append("Файлы уже на диске. Не проси загрузить их снова.")
    saw_image = False
    for name, path in files:
        file = Path(path)
        is_image = file.suffix.lower() in _IMAGE_SUFFIXES
        lines.append(f"- **{name}**")
        lines.append(f"  Путь: `{path}`")
        if not is_image:
            lines.append("  Это документ. Прочитай его через read_file по этому пути.")
            continue
        saw_image = True
        lines.append("  Тип: изображение. Не вызывай read_file для этого файла.")
        description = ""
        try:
            if file.is_file():
                description = await describe_image(
                    file, profile=profile, conversation_id=conversation_id
                )
        except Exception as exc:
            description = f"(Не удалось распознать изображение: {exc})"
        if description and description.strip():
            lines.append("  Содержимое / распознавание (vision, уже выполнено):")
            lines.append("  ```")
            lines.append(description.strip())
            lines.append("  ```")
        else:
            lines.append("  (Распознавание не вернуло описание.)")
    if saw_image:
        lines.append("")
        lines.append(
            "Опирайся на распознавание выше. "
            "Чтобы изменить фото или сделать видео, вызови generate_image или generate_video "
            "и передай эти пути в references."
        )
    return "\n".join(lines), visible


@router.websocket("/voice/live")
async def voice_live(ws: WebSocket) -> None:
    """PCM16 in, PCM16 out, plus JSON transcripts. Send ``{"type":"barge"}`` to interrupt."""
    await ws.accept()
    try:
        session, profile, user = await open_voice_session(ws)
    except HTTPException as exc:
        await ws.send_json({"type": "error", "text": str(exc.detail)})
        await ws.close(code=1008)
        return
    except Exception as exc:
        logger.exception("Live voice session failed to start")
        detail = " ".join(str(exc).split())[:160] or "voice session failed to start"
        await ws.send_json({"type": "error", "text": "Voice session failed to start: " + detail})
        await ws.close(code=1011)
        return

    from core.voice.rooms import rooms

    ended = False
    queue, snapshot = session.attach()

    async def inbound() -> None:
        nonlocal ended
        while True:
            message = await ws.receive()
            if message.get("type") == "websocket.disconnect":
                return
            raw = message.get("bytes")
            if raw:
                session.push_pcm(raw)
                continue
            text = message.get("text")
            if not text:
                continue
            try:
                payload = json.loads(text)
            except json.JSONDecodeError:
                continue
            kind = payload.get("type")
            if kind in {"barge", "interrupt"}:
                await session.interrupt()
            elif kind == "say":
                text = str(payload.get("text") or "")
                mode = str(payload.get("mode") or "")
                if text.startswith("/"):
                    session.handle_command(text)
                else:
                    agent_text, shown = await _voice_prompt_with_files(
                        text,
                        profile=profile,
                        conversation_id=str(getattr(session, "conversation_id", "") or ""),
                    )
                    session.submit_text(agent_text, mode, shown=shown)
            elif kind == "mode":
                chosen = session.set_execution_mode(str(payload.get("mode") or "auto"))
                await ws.send_json({"type": "cue", "state": "mode", "text": chosen})
            elif kind == "command":
                session.handle_command(str(payload.get("text") or ""))
            elif kind == "plan":
                session.decide_plan(
                    str(payload.get("id") or ""),
                    str(payload.get("choice") or ""),
                    str(payload.get("feedback") or ""),
                )
            elif kind == "tool":
                session.decide_tool(str(payload.get("id") or ""), bool(payload.get("allow")))
            elif kind == "device":
                session.resolve_device(
                    str(payload.get("id") or ""),
                    bool(payload.get("ok")),
                    str(payload.get("text") or ""),
                )
            elif kind == "stop":
                ended = True
                rooms.drop(profile, user)
                session.close()
                return
            elif kind in {"new", "switch"}:
                requested = str(payload.get("conversation_id") or "").strip()
                session.begin_conversation(requested, announce=False)

    reader = __import__("asyncio").create_task(inbound(), name="holix-voice-in")
    try:
        for event in snapshot:
            await _send_event(ws, event)
        while True:
            event = await queue.get()
            if event is None:
                break
            await _send_event(ws, event)
    except WebSocketDisconnect:
        pass
    finally:
        reader.cancel()
        if ended:
            session.close()
        else:
            session.detach(queue)


async def _send_event(ws: WebSocket, event: VoiceEvent) -> None:
    if event.type == "audio" and event.pcm:
        await ws.send_bytes(event.pcm)
        return
    payload = {
        "type": event.type,
        "text": event.text,
        "final": event.final,
        "state": event.state,
    }
    if event.tool_name:
        payload["name"] = event.tool_name
    if event.type in {"tool", "plan"}:
        payload["id"] = event.tool_id
        payload["args"] = event.tool_args
    if event.type == "device":
        payload["id"] = event.tool_id
        payload["action"] = event.text
        payload["args"] = event.tool_args
    await ws.send_json(payload)
