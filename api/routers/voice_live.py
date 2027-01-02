"""Live voice WebSocket. The browser page lives in the voice UI extension."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid
from pathlib import Path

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
    folder: str = ""
    rel: str = ""


def phone_workspace_file(profile: str, folder: str, rel: str) -> tuple[Path, Path]:
    """Directory and file for a phone-picked workspace under the profile tree.

    The phone cannot hand the agent its own filesystem path. Files land in
    ``<profile>/workspace/phone/<folder>/`` so a workspace pin can read them.
    Each path piece is a single file name, then the result must stay under
    that profile directory.
    """
    from core.profile.names import ProfileNameError, _realpath_under, profile_dir_for_name

    def leaf(value: str) -> str:
        # basename drops any directory the client tried to sneak in.
        name = os.path.basename(value.replace("\\", "/").replace("\x00", ""))
        name = name.strip().strip(".")
        if not name or name in {".", ".."}:
            return ""
        return name[:80]

    base = profile_dir_for_name(profile) / "workspace" / "phone"
    try:
        root = _realpath_under(base, leaf(folder) or "folder")
    except ProfileNameError as exc:
        raise HTTPException(status_code=400, detail="bad folder") from exc

    raw = str(rel or "").replace("\\", "/")
    if raw.startswith("/") or raw in {".", ".."} or raw.startswith("../") or "/../" in f"/{raw}/":
        raise HTTPException(status_code=400, detail="bad path")
    parts: list[str] = []
    for part in raw.split("/"):
        if part in {"", "."}:
            continue
        name = leaf(part)
        if not name:
            raise HTTPException(status_code=400, detail="bad path")
        parts.append(name)
    try:
        target = _realpath_under(root, *parts) if parts else root
    except ProfileNameError as exc:
        raise HTTPException(status_code=400, detail="bad path") from exc
    return root, target


class VoiceSettingsBody(BaseModel):
    voice: str = ""
    show_chat: bool | None = None
    voice_replies: bool | None = None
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
    if (body.folder or "").strip():
        root, target = phone_workspace_file(
            _profile_name(profile), body.folder, body.rel or body.name
        )
        root.mkdir(parents=True, exist_ok=True)
        if target == root:
            return {"path": str(root), "root": str(root), "name": root.name}
        if not raw or len(raw) > 12_000_000:
            raise HTTPException(status_code=413, detail="file is empty or too large")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)
        return {"path": str(target), "root": str(root), "name": target.name}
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
    name = _profile_name(profile)
    payload = dialogue_settings(name)
    try:
        from core.voice.media_shelf import profile_library

        payload["library"] = profile_library(name)
    except Exception:
        payload["library"] = []
    return payload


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
            voice_replies=body.voice_replies,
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
    autonomous: bool = False,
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
            autonomous=autonomous,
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
    autonomous = (ws.query_params.get("autonomous") or "").strip() == "1"

    async def build() -> LiveVoiceSession:
        return await session_for_profile(
            ws.app.state.dishka_container,
            profile=profile,
            conversation_id=conversation or f"voice-{profile}-{user}",
            sample_rate=rate,
            confirm_tools=not autonomous,
            autonomous=autonomous,
        )

    parallel = (ws.query_params.get("parallel") or "").strip() == "1"
    room_id = conversation if parallel else ""
    last_error: Exception | None = None
    for _attempt in range(2):
        try:
            session = await rooms.acquire(profile, user, build, room_id)
        except HTTPException:
            raise
        except Exception as exc:
            last_error = exc
            rooms.drop(profile, user, room_id)
            continue
        requested = (ws.query_params.get("conversation_id") or "").strip()
        if not parallel and requested and getattr(session, "conversation_id", "") != requested:
            rooms.drop(profile, user, room_id)
            if not session.closed:
                session.close()
            continue
        worker = getattr(session, "_worker", None)
        if session.closed or (worker is not None and worker.done()):
            rooms.drop(profile, user, room_id)
            last_error = RuntimeError("voice session stopped")
            continue
        hooks = getattr(session, "hooks", None)
        if hooks is not None:
            hooks.confirm_tools = not autonomous
            hooks.autonomous = autonomous
        session.set_text_only((ws.query_params.get("text_only") or "").strip() == "1")
        logger.info(
            "voice dialogue profile=%s user=%s conversation=%s autonomous=%s",
            profile,
            user,
            session.conversation_id,
            autonomous,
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
    parallel = (ws.query_params.get("parallel") or "").strip() == "1"
    # Agent-brief progress and turn events share one socket; serialize the frames.
    send_lock = asyncio.Lock()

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
                    from core.runtime.quote_reply import format_quoted_turn

                    agent_text, shown = await _voice_prompt_with_files(
                        text,
                        profile=profile,
                        conversation_id=str(getattr(session, "conversation_id", "") or ""),
                    )
                    agent_text = format_quoted_turn(agent_text, payload.get("quote"))
                    session.submit_text(
                        agent_text,
                        mode,
                        shown=shown,
                        run_agent=str(payload.get("agent") or "").strip(),
                    )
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
            elif kind == "skill":
                session.decide_skill(
                    str(payload.get("id") or ""),
                    bool(payload.get("approve")),
                )
            elif kind == "ask":
                session.decide_ask(str(payload.get("id") or ""), str(payload.get("text") or ""))
            elif kind == "workspace":
                folder = str(payload.get("text") or "").strip()
                marker = payload.get("phone")
                on_phone = marker is True or str(marker or "").strip().lower() in {
                    "1",
                    "true",
                    "yes",
                    "on",
                }
                if folder:
                    session.pin_workspace(folder, phone=on_phone)
                else:
                    session.announce_workspace()
            elif kind == "agent":
                # Custom agent for voice turns: they carry no say payload.
                session.set_run_agent(str(payload.get("name") or ""))
            elif kind == "text_only":
                flag = payload.get("on")
                session.set_text_only(
                    flag is True or str(flag).strip().lower() in {"1", "true", "yes", "on"}
                )
            elif kind == "device":
                session.resolve_device(
                    str(payload.get("id") or ""),
                    bool(payload.get("ok")),
                    str(payload.get("text") or ""),
                )
            elif kind == "stop":
                ended = True
                rooms.drop(
                    profile,
                    user,
                    str(getattr(session, "conversation_id", "") or "") if parallel else "",
                )
                session.close()
                return
            elif kind == "agents":
                await _handle_agents(ws, session, profile, payload, lock=send_lock)
            elif kind == "bots":
                await _handle_bots(ws, profile, payload, lock=send_lock)
            elif kind == "search":
                await _handle_search(ws, profile, payload, lock=send_lock)
            elif kind == "reflexion":
                await _handle_reflexion(ws, profile, payload, lock=send_lock)
            elif kind == "todos":
                await _handle_todos(ws, session, profile, payload, lock=send_lock)
            elif kind == "monitor":
                await _handle_monitor(ws, session, profile, payload, lock=send_lock)
            elif kind in {"new", "switch"}:
                previous = str(getattr(session, "conversation_id", "") or "")
                requested = str(payload.get("conversation_id") or "").strip()
                session.begin_conversation(requested, announce=False)
                _drop_presence(profile, previous, client_id)
                await _announce_peers(ws, profile, session.conversation_id, client_id)

    import uuid

    from core.runtime.session_presence import drop as _drop_presence
    from core.runtime.session_presence import peer_warning, touch

    client_id = (ws.query_params.get("client") or "").strip() or f"dialogue-{uuid.uuid4().hex[:12]}"

    async def _announce_peers(
        socket: WebSocket, prof: str, conversation_id: str, client: str
    ) -> None:
        others = touch(prof, conversation_id, client, "dialogue")
        if not others:
            return
        try:
            await socket.send_json({"type": "peers", "text": peer_warning(others)})
        except Exception:
            logger.debug("peer warning was not sent", exc_info=True)

    await _announce_peers(
        ws, profile, str(getattr(session, "conversation_id", "") or ""), client_id
    )

    reader = __import__("asyncio").create_task(inbound(), name="holix-voice-in")
    try:
        for event in snapshot:
            async with send_lock:
                await _send_event(ws, event)
        while True:
            event = await queue.get()
            if event is None:
                break
            async with send_lock:
                await _send_event(ws, event)
    except WebSocketDisconnect:
        pass
    finally:
        reader.cancel()
        _drop_presence(profile, str(getattr(session, "conversation_id", "") or ""), client_id)
        if ended:
            session.close()
        else:
            session.detach(queue)


async def _agents_send(ws: WebSocket, lock: asyncio.Lock, payload: dict) -> None:
    async with lock:
        await ws.send_json(payload)


def _agent_error(exc: Exception) -> str:
    return " ".join(str(exc).split())[:300] or "Ошибка"


def _agent_items(profile: str, agent: object) -> list[dict]:
    """Custom agents from the shared sub-agent registry plus built-in types."""
    from core.subagents.registry import list_available_subagents
    from core.subagents.store import SubAgentTypeStore

    items: list[dict] = []
    custom: dict = {}
    try:
        custom = SubAgentTypeStore(profile).load_types()
    except Exception:
        logger.debug("custom agent registry unavailable", exc_info=True)
    for _name, entry in sorted(custom.items()):
        row = entry.to_dict()
        row["builtin"] = False
        items.append(row)
    try:
        builtins = list_available_subagents(profile=profile)
    except Exception:
        builtins = []
    for row in builtins:
        name = str(row.get("name") or "").strip()
        if not name or name in custom:
            continue
        items.append(_builtin_row(profile, name, agent, fallback=str(row.get("description") or "")))
    return items


def _builtin_row(
    profile: str,
    name: str,
    agent: object,
    *,
    fallback: str = "",
) -> dict:
    """Built-in type merged with its profile overlay and MCP/skill bindings."""
    from core.subagents.registry import get_subagent_config
    from core.subagents.store import SubAgentOverlayStore

    cfg = getattr(agent, "config", None)
    mcp_assign = dict(getattr(cfg, "mcp_assignments", None) or {})
    skill_assign = dict(getattr(cfg, "skill_assignments", None) or {})
    base_description = fallback
    base_tools: list[str] = []
    try:
        base = get_subagent_config(name, profile=profile)
        base_description = str(getattr(base, "description", "") or fallback)
        base_tools = list(getattr(base, "tools", []) or [])
    except Exception:
        pass
    try:
        overlay = SubAgentOverlayStore(profile).get(name)
    except Exception:
        overlay = None
    return {
        "name": name,
        "description": (
            overlay.description if overlay and overlay.description else base_description
        ),
        "system_prompt": (overlay.system_prompt if overlay and overlay.system_prompt else "") or "",
        "tools": (list(overlay.tools) if overlay and overlay.tools is not None else base_tools),
        # Built-ins keep their profile bindings; the tab shows them.
        "skills": list(skill_assign.get(name) or []),
        "skills_inherit": name not in skill_assign,
        "mcp_servers": list(mcp_assign.get(name) or []),
        "mcp_inherit": name not in mcp_assign,
        "model_slot": (overlay.model_slot or "") if overlay else "",
        "builtin": True,
        "overridden": overlay is not None,
    }


def _agent_model_menu(profile: str) -> dict:
    """Models an agent may pin, plus the profile's main model."""
    from core.models.menu import build_models_menu

    main_model = ""
    provider = ""
    models: list[dict] = []
    try:
        menu = build_models_menu(profile)
    except Exception:
        logger.debug("agent model menu unavailable", exc_info=True)
        return {"main_model": "", "provider": "", "models": []}
    for preset in menu.presets:
        if preset.slot_id == "main" and preset.model:
            main_model = str(preset.model)
            provider = str(preset.provider or "")
            break
    seen: set[tuple[str, str]] = set()
    for prov in menu.providers:
        if not provider:
            provider = str(prov.name or "")
        for mid in prov.models:
            name = str(mid or "").strip()
            if not name:
                continue
            key = (prov.name, name)
            if key in seen:
                continue
            seen.add(key)
            models.append({"id": f"prov:{prov.name}:{name}", "label": name})
    return {"main_model": main_model, "provider": provider, "models": models}


def _agent_catalog(agent: object, profile: str = "") -> dict:
    """Installed MCP servers, skills, and models offered to the Agents editor."""
    from core.mcp.assign import mcp_server_incomplete

    cfg = getattr(agent, "config", None)
    defs = getattr(cfg, "mcp_servers", None) or {}
    servers: list[dict] = []
    for name, raw in sorted(defs.items()):
        if mcp_server_incomplete(raw):
            continue
        item = {"name": name, "transport": "stdio", "command": "", "url": ""}
        if isinstance(raw, dict):
            item["transport"] = str(raw.get("transport") or "stdio")
            item["command"] = str(raw.get("command") or "")
            item["url"] = str(raw.get("url") or "")
        servers.append(item)
    skills: list[dict] = []
    try:
        raw_skills = agent.get_skills() if hasattr(agent, "get_skills") else {}
    except Exception:
        raw_skills = {}
    for name, skill in sorted((raw_skills or {}).items()):
        skills.append(
            {
                "name": name,
                "description": str((skill or {}).get("description") or ""),
                "category": str((skill or {}).get("category") or ""),
            }
        )
    menu = (
        _agent_model_menu(profile) if profile else {"main_model": "", "provider": "", "models": []}
    )
    return {"servers": servers, "skills": skills, **menu}


_brief_tasks: dict[tuple[int, str], asyncio.Task] = {}


async def _handle_todos(
    ws: WebSocket,
    session: object,
    profile: str,
    payload: dict,
    *,
    lock: asyncio.Lock,
) -> None:
    """Current session checklist: lets the client pin it before the next todo_write."""
    op = str(payload.get("op") or "get").strip().lower()
    if op not in {"get", "list"}:
        return
    cid = (
        str(
            payload.get("conversation_id") or getattr(session, "conversation_id", "") or "default"
        ).strip()
        or "default"
    )
    rows: list[dict] = []
    try:
        from core.runtime.todo_list import get_todos, items_as_dicts

        rows = items_as_dicts(get_todos(profile, cid))
    except Exception:
        logger.debug("todos: could not read the session checklist", exc_info=True)
    await _agents_send(
        ws,
        lock,
        {"type": "todos", "op": "info", "conversation_id": cid, "items": rows},
    )


async def _handle_monitor(
    ws: WebSocket,
    session: object,
    profile: str,
    payload: dict,
    *,
    lock: asyncio.Lock,
) -> None:
    """Live activity for the current dialogue: sub-agents, tasks, processes."""
    import time as _time

    op = str(payload.get("op") or "").strip().lower()
    agent = getattr(getattr(session, "hooks", None), "_agent", None)
    conversation_id = str(getattr(session, "conversation_id", "") or "")

    if op == "list":
        rows: dict[str, list[dict]] = {"subagents": [], "tasks": [], "processes": [], "mcp": []}
        manager = getattr(agent, "subagents", None)
        try:
            handles = (
                manager.list_active()
                if manager is not None and hasattr(manager, "list_active")
                else []
            )
        except Exception:
            handles = []
        for handle in handles:
            try:
                row = handle.to_status_dict(include_activity=True, include_result=False)
            except Exception:
                continue
            row["activity_log"] = list(row.get("activity_log") or [])[-12:]
            row["awaiting_user"] = bool(getattr(handle, "awaiting_user", False))
            rows["subagents"].append(row)
        try:
            from core.runtime.agent_tasks import get_agent_task_registry

            rows["tasks"] = get_agent_task_registry().snapshot(
                profile=profile, conversation_id=conversation_id
            )
        except Exception:
            logger.debug("monitor: tasks unavailable", exc_info=True)
        try:
            from core.runtime.background_process import get_background_process_registry
            from core.runtime.background_process_health import tail_log_file

            registry = get_background_process_registry(profile)
            for record in registry.list_for_scope(profile=profile, conversation_id=conversation_id):
                running = record.is_running()
                rows["processes"].append(
                    {
                        "id": record.process_id,
                        "label": record.label,
                        "command": record.command,
                        "pid": record.pid,
                        "running": running,
                        "elapsed": max(0, int(_time.time() - record.started_at)),
                        "log": tail_log_file(record.log_path, max_lines=12)
                        if running and record.log_path
                        else "",
                    }
                )
        except Exception:
            logger.debug("monitor: processes unavailable", exc_info=True)
        try:
            from core.mcp.progress import get_mcp_progress

            rows["mcp"] = get_mcp_progress().snapshot(
                profile=profile, conversation_id=conversation_id
            )
        except Exception:
            logger.debug("monitor: mcp progress unavailable", exc_info=True)
        await _agents_send(ws, lock, {"type": "monitor", "op": "list", "rows": rows})
        return

    if op == "stop":
        kind = str(payload.get("kind") or "").strip().lower()
        ident = str(payload.get("id") or "").strip()
        try:
            if not ident:
                raise ValueError("Не указан идентификатор")
            if kind == "subagent":
                manager = getattr(agent, "subagents", None)
                if manager is None or not hasattr(manager, "terminate"):
                    raise ValueError("Субагенты недоступны")
                stopped = await manager.terminate(ident)
                text = "Агент остановлен" if stopped else "Агент уже завершён или не найден"
            elif kind == "task":
                from core.runtime.agent_tasks import get_agent_task_registry

                text = await get_agent_task_registry().stop(ident)
            elif kind == "process":
                from core.runtime.background_process import get_background_process_registry

                record = await get_background_process_registry(profile).stop(ident)
                text = "Процесс остановлен" if record else "Процесс не найден"
            else:
                raise ValueError("Неизвестный тип активности")
        except Exception as exc:
            await _agents_send(
                ws,
                lock,
                {"type": "monitor", "op": "stop", "ok": False, "text": _agent_error(exc)},
            )
            return
        await _agents_send(ws, lock, {"type": "monitor", "op": "stop", "ok": True, "text": text})
        return


def _reflexion_flag(value: object) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


async def _handle_reflexion(
    ws: WebSocket,
    profile: str,
    payload: dict,
    *,
    lock: asyncio.Lock,
) -> None:
    """Desktop Reflexion switch and verification steps (1–10) over the voice socket."""
    op = str(payload.get("op") or "").strip().lower()
    from types import SimpleNamespace

    from core.runtime.agent_sessions import get_agent_session
    from integrations.messenger.reflexion_settings import (
        reflexion_settings_for_host,
        set_reflexion_for_host,
    )

    try:
        agent = get_agent_session(profile)
    except Exception:
        agent = None
    host = SimpleNamespace(profile=profile, agent=agent)
    if op == "get":
        current = reflexion_settings_for_host(host)
        await _agents_send(ws, lock, {"type": "reflexion", "op": "info", **current})
        return
    if op == "save":
        try:
            enabled = payload.get("enabled", None)
            steps = payload.get("steps", None)
            saved = set_reflexion_for_host(
                host,
                enabled=None if enabled is None else _reflexion_flag(enabled),
                steps=None if steps is None else steps,
            )
        except Exception as exc:
            await _agents_send(
                ws,
                lock,
                {"type": "reflexion", "op": "save", "ok": False, "text": _agent_error(exc)},
            )
            return
        await _agents_send(
            ws,
            lock,
            {"type": "reflexion", "op": "save", "ok": True, **saved},
        )
        return


async def _handle_search(
    ws: WebSocket,
    profile: str,
    payload: dict,
    *,
    lock: asyncio.Lock,
) -> None:
    """Web search settings over the voice socket: get / save."""
    op = str(payload.get("op") or "").strip().lower()
    from core.search.catalog import SEARCH_PROVIDERS
    from core.search.config import SearchConfig
    from core.search.engine import set_search_config
    from core.search.setup_helpers import (
        load_profile_search,
        maybe_store_search_secret,
        save_profile_search,
    )

    if op == "get":
        config = load_profile_search(profile)
        catalog = [
            {
                "key": spec.key,
                "display_name": spec.display_name,
                "description": spec.description,
                "requires_config": spec.requires_config,
                "config_prompts": dict(spec.config_prompts),
                "defaults": dict(spec.defaults),
                "secret_fields": list(spec.secret_fields),
                "env_hints": dict(spec.env_hints),
            }
            for spec in SEARCH_PROVIDERS
        ]
        runtime = None
        try:
            from core.runtime.agent_sessions import get_agent_session

            live = get_agent_session(profile)
            engine = getattr(live, "search", None) if live is not None else None
            engine_cfg = getattr(engine, "_config", None)
            if engine_cfg is not None:
                runtime = {"providers": engine_cfg.enabled_providers()}
        except Exception:
            runtime = None
        await _agents_send(
            ws,
            lock,
            {
                "type": "search",
                "op": "info",
                "config": config,
                "catalog": catalog,
                "runtime": runtime,
            },
        )
        return
    if op == "save":
        raw = payload.get("config") if isinstance(payload.get("config"), dict) else {}
        try:
            cfg = SearchConfig.from_dict(raw)
            if not cfg.enabled_providers():
                raise ValueError("Выберите поисковую систему")
            if cfg.searxng.get("enabled") and not str(cfg.searxng.get("base_url") or "").strip():
                raise ValueError("Укажите адрес SearXNG")
            fire = dict(cfg.firecrawl or {})
            key = str(fire.get("api_key") or "").strip()
            if fire.get("enabled") and key and not key.startswith("${"):
                fire["api_key"] = maybe_store_search_secret(
                    "FIRECRAWL_API_KEY", key, profile=profile
                )
                cfg.firecrawl = fire
            save_profile_search(profile, cfg.to_profile_dict())
            set_search_config(cfg)
            # Инструмент web_search берёт движок из живого агента, а он кеширует
            # провайдеров при создании. Обновляем и его, иначе поиск продолжит
            # ходить в прежний провайдер до перезапуска шлюза.
            try:
                from core.runtime.agent_sessions import get_agent_session
                from core.search.engine import SearchEngine

                live = get_agent_session(profile)
                if live is not None:
                    live.search = SearchEngine(cfg)
            except Exception:
                logger.debug("search: could not refresh the live engine", exc_info=True)
        except Exception as exc:
            await _agents_send(
                ws,
                lock,
                {"type": "search", "op": "save", "ok": False, "text": _agent_error(exc)},
            )
            return
        await _agents_send(
            ws,
            lock,
            {"type": "search", "op": "save", "ok": True, "config": cfg.to_profile_dict()},
        )
        return


def _bot_start_flag(value: object) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    return None


async def _handle_bots(
    ws: WebSocket,
    profile: str,
    payload: dict,
    *,
    lock: asyncio.Lock,
) -> None:
    """Bots tab RPC over the voice socket.

    Ops: list, save, start, stop, delete, save_group, delete_group,
    save_group_workspace.
    """
    from core.bots.runner import kick_bot, stop_bot_task
    from core.bots.store import BotStore, slug_group

    op = str(payload.get("op") or "").strip().lower()
    store = BotStore(profile)

    async def send(body: dict) -> None:
        await _agents_send(ws, lock, body)

    if op == "list":
        await send(
            {
                "type": "bots",
                "op": "list",
                "items": store.list_bots(),
                "groups": store.list_groups(),
                "group_workspaces": store.list_group_workspaces(),
            }
        )
        return
    if op == "board":
        from core.bots.board import board_view

        view = board_view(profile, str(payload.get("name") or payload.get("group") or ""))
        await send({"type": "bots", "op": "board", "ok": True, **view})
        return
    if op == "save_group_workspace":
        phone = payload.get("phone") in {True, "true", "1", 1, "yes", "on"}
        try:
            folder = store.set_group_workspace(
                str(payload.get("name") or ""),
                str(payload.get("workspace") or ""),
                phone=phone,
            )
        except ValueError as exc:
            await send(
                {
                    "type": "bots",
                    "op": "group_workspace_saved",
                    "ok": False,
                    "text": _agent_error(exc),
                }
            )
            return
        await send(
            {
                "type": "bots",
                "op": "group_workspace_saved",
                "ok": True,
                "name": slug_group(str(payload.get("name") or "")),
                "workspace": folder,
                "group_workspaces": store.list_group_workspaces(),
            }
        )
        return
    if op == "save_group":
        try:
            label = store.save_group(str(payload.get("name") or ""))
        except ValueError as exc:
            await send(
                {"type": "bots", "op": "group_saved", "ok": False, "text": _agent_error(exc)}
            )
            return
        await send(
            {
                "type": "bots",
                "op": "group_saved",
                "ok": True,
                "name": label,
                "groups": store.list_groups(),
            }
        )
        return
    if op == "delete_group":
        try:
            removed = store.remove_group(str(payload.get("name") or ""))
        except ValueError as exc:
            await send(
                {"type": "bots", "op": "group_deleted", "ok": False, "text": _agent_error(exc)}
            )
            return
        await send(
            {
                "type": "bots",
                "op": "group_deleted",
                "ok": removed,
                "groups": store.list_groups(),
            }
        )
        return
    if op == "save":
        item = payload.get("item") if isinstance(payload.get("item"), dict) else {}
        previous = str(item.get("id") or "").strip()
        try:
            saved = store.upsert(
                str(item.get("name") or ""),
                str(item.get("brief") or ""),
                schedule=str(item.get("schedule") or ""),
                group=str(item.get("group") or ""),
                start=_bot_start_flag(item.get("start")),
                workspace=str(item.get("workspace") or "") if "workspace" in item else None,
                agent=str(item.get("agent") or "") if "agent" in item else None,
                keep_id=previous,
            )
        except ValueError as exc:
            await send({"type": "bots", "op": "saved", "ok": False, "text": _agent_error(exc)})
            return
        saved_id = str(saved.get("id") or "")
        if previous and previous != saved_id:
            stop_bot_task(profile, previous)
        if str(saved.get("schedule") or "").strip() and saved.get("state") == "running":
            kick_bot(profile, saved_id)
        elif not str(saved.get("schedule") or "").strip():
            stop_bot_task(profile, saved_id)
        await send({"type": "bots", "op": "saved", "ok": True, "item": saved})
        return
    if op in {"start", "stop"}:
        name = str(payload.get("name") or "").strip()
        try:
            row = store.set_state(name, "running" if op == "start" else "stopped")
        except ValueError as exc:
            await send({"type": "bots", "op": op, "ok": False, "text": _agent_error(exc)})
            return
        if row is None:
            await send({"type": "bots", "op": op, "ok": False, "text": "Нет такого бота"})
            return
        if (
            op == "start"
            and str(row.get("schedule") or "").strip()
            and row.get("state") == "running"
        ):
            kick_bot(profile, str(row.get("id") or ""))
        elif op == "stop":
            stop_bot_task(profile, str(row.get("id") or ""))
        await send({"type": "bots", "op": op, "ok": True, "item": row})
        return
    if op == "delete":
        name = str(payload.get("name") or "").strip()
        try:
            removed = store.remove(name)
        except ValueError as exc:
            await send({"type": "bots", "op": "deleted", "ok": False, "text": _agent_error(exc)})
            return
        if removed:
            stop_bot_task(profile, name)
        await send({"type": "bots", "op": "deleted", "ok": removed, "name": name})


async def _handle_agents(
    ws: WebSocket,
    session: object,
    profile: str,
    payload: dict,
    *,
    lock: asyncio.Lock,
) -> None:
    """Agents tab RPC over the voice socket (no new HTTP route / Swift rebuild).

    Ops: ``list``, ``catalog``, ``save``, ``delete``, ``brief``, ``brief_cancel``.
    """
    op = str(payload.get("op") or "").strip().lower()
    agent = getattr(getattr(session, "hooks", None), "_agent", None)
    if op == "list":
        items = _agent_items(profile, agent)
        await _agents_send(ws, lock, {"type": "agents", "op": "list", "items": items})
        return
    if op == "catalog":
        await _agents_send(
            ws, lock, {"type": "agents", "op": "catalog", **_agent_catalog(agent, profile)}
        )
        return
    if op == "save":
        from core.subagents.registry import get_subagent_config, is_builtin_subagent
        from core.subagents.store import (
            CustomSubAgentType,
            SubAgentOverlayStore,
            SubAgentTypeStore,
            sync_custom_type_profile_bindings,
        )

        item = payload.get("item") if isinstance(payload.get("item"), dict) else {}
        name = str(item.get("name") or "").strip().lower()
        try:
            if is_builtin_subagent(name):
                # Built-in definitions live in code; the edit is stored as an
                # overlay, exactly like the TUI sub-agent type manager does.
                base = get_subagent_config(name, profile=profile)
                prompt = str(item.get("system_prompt") or "").strip()
                SubAgentOverlayStore(profile).merge(
                    name,
                    description=str(item.get("description") or "").strip() or None,
                    system_prompt=prompt or None,
                    tools=[
                        str(t) for t in (item.get("tools") or base.tools or []) if str(t).strip()
                    ]
                    or None,
                    model_slot=str(item.get("model_slot") or "").strip() or None,
                )
                binding = CustomSubAgentType(
                    name=name,
                    description=str(item.get("description") or base.description or ""),
                    system_prompt=prompt or base.system_prompt or "",
                    tools=list(item.get("tools") or base.tools or []),
                    skills=[str(s) for s in (item.get("skills") or []) if str(s).strip()],
                    skills_inherit=bool(item.get("skills_inherit", True)),
                    mcp_servers=[str(s) for s in (item.get("mcp_servers") or []) if str(s).strip()],
                    mcp_inherit=bool(item.get("mcp_inherit", True)),
                    model_slot=str(item.get("model_slot") or ""),
                )
                sync_custom_type_profile_bindings(profile, binding)
                row = _builtin_row(profile, name, agent)
            else:
                custom = CustomSubAgentType.from_dict(item)
                if custom.name in {"main", "default", "inherit", "parent"}:
                    raise ValueError(f"Имя '{custom.name}' зарезервировано за основным агентом")
                custom = SubAgentTypeStore(profile).upsert(custom)
                sync_custom_type_profile_bindings(profile, custom)
                row = custom.to_dict()
                row["builtin"] = False
        except Exception as exc:
            await _agents_send(
                ws,
                lock,
                {"type": "agents", "op": "saved", "ok": False, "text": _agent_error(exc)},
            )
            return
        await _agents_send(ws, lock, {"type": "agents", "op": "saved", "ok": True, "item": row})
        return
    if op == "delete":
        from core.subagents.registry import is_builtin_subagent
        from core.subagents.store import (
            SubAgentOverlayStore,
            SubAgentTypeStore,
            cleanup_custom_type_profile_bindings,
        )

        name = str(payload.get("name") or "").strip().lower()
        try:
            if is_builtin_subagent(name):
                # Delete on a built-in means "reset to defaults".
                SubAgentOverlayStore(profile).remove(name)
                cleanup_custom_type_profile_bindings(profile, name)
            else:
                removed = SubAgentTypeStore(profile).remove(name)
                if removed is not None:
                    cleanup_custom_type_profile_bindings(profile, removed.name)
        except Exception as exc:
            await _agents_send(
                ws,
                lock,
                {"type": "agents", "op": "deleted", "ok": False, "text": _agent_error(exc)},
            )
            return
        await _agents_send(
            ws,
            lock,
            {"type": "agents", "op": "deleted", "ok": True, "name": name},
        )
        return
    if op == "brief":
        req_id = str(payload.get("id") or "").strip() or uuid.uuid4().hex[:8]
        key = (id(ws), req_id)
        previous = _brief_tasks.get(key)
        if previous is not None and not previous.done():
            previous.cancel()
        task = asyncio.create_task(
            _brief_agent(
                ws,
                agent,
                profile,
                str(payload.get("brief") or "").strip(),
                str(payload.get("name") or "").strip(),
                req_id,
                lock=lock,
            ),
            name="holix-agent-brief",
        )
        _brief_tasks[key] = task

        def _forget(done: asyncio.Task, key: tuple[int, str] = key) -> None:
            _brief_tasks.pop(key, None)

        task.add_done_callback(_forget)
        return
    if op == "brief_cancel":
        key = (id(ws), str(payload.get("id") or "").strip())
        task = _brief_tasks.get(key)
        if task is not None and not task.done():
            task.cancel()


async def _brief_agent(
    ws: WebSocket,
    agent: object,
    profile: str,
    brief: str,
    name: str,
    req_id: str,
    *,
    lock: asyncio.Lock,
) -> None:
    """Expand a short brief into a full custom agent, streaming progress."""
    import time

    from core.subagents.from_description import (
        _LLM_EXPAND_SYSTEM,
        build_custom_type_from_brief,
        expand_system_prompt,
    )
    from core.subagents.store import SubAgentTypeStore

    async def send(payload: dict) -> None:
        try:
            await _agents_send(ws, lock, {"type": "agents", "op": "brief", "id": req_id, **payload})
        except Exception:
            # The tab is gone — stop spending tokens on a prompt nobody sees.
            raise asyncio.CancelledError() from None

    if len(brief) < 8:
        await send({"state": "error", "text": "Опишите агента хотя бы одной фразой"})
        return
    await send({"state": "start"})

    existing: list[str] = []
    try:
        existing = list(SubAgentTypeStore(profile).load_types().keys())
    except Exception:
        existing = []

    text = ""
    started = time.perf_counter()
    last_usage = None
    client = getattr(agent, "client", None)
    model = str(getattr(agent, "model", "") or "")
    if client is not None and model:
        try:
            from core.llm.usage import (
                emit_llm_call_usage,
                resolve_usage,
                usage_dict_from_stream_chunk,
            )

            messages = [
                {"role": "system", "content": _LLM_EXPAND_SYSTEM},
                {
                    "role": "user",
                    "content": f"User brief:\n{brief}\n\nWrite the system prompt now.",
                },
            ]
            stream = await client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=0.4,
                max_tokens=1800,
                stream=True,
            )
            async for chunk in stream:
                chunk_usage = usage_dict_from_stream_chunk(chunk)
                if chunk_usage:
                    last_usage = chunk_usage
                choices = getattr(chunk, "choices", None) or []
                if not choices:
                    continue
                piece = getattr(choices[0].delta, "content", "") or ""
                if not piece:
                    continue
                text += piece
                await send({"state": "delta", "text": piece, "chars": len(text)})
            usage = resolve_usage(
                stream_usage=last_usage,
                messages=messages,
                completion_text=text,
                model=model,
            )
            emit_llm_call_usage(
                agent,
                model=model,
                step=0,
                conversation_id="agents",
                usage=usage,
                duration_ms=(time.perf_counter() - started) * 1000.0,
                finish_reason="agent_brief",
                estimated=last_usage is None,
                operation_name="agent_brief",
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.info("agent brief LLM failed: %s", exc)
            text = ""

    generated = text.strip()
    if len(generated) < 80:
        # Deterministic fallback: never return an empty role.
        generated = expand_system_prompt(brief)
    try:
        custom = build_custom_type_from_brief(
            brief,
            name=name or None,
            existing_names=existing,
            system_prompt=generated,
        )
    except Exception as exc:
        await send({"state": "error", "text": _agent_error(exc)})
        return
    row = custom.to_dict()
    row["builtin"] = False
    await send({"state": "done", "item": row})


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
    if event.speaker:
        payload["speaker"] = event.speaker
    if event.tool_args:
        payload["args"] = event.tool_args
    if event.type in {"tool", "plan", "ask", "skill"}:
        payload["id"] = event.tool_id
        payload["args"] = event.tool_args
    if event.type == "device":
        payload["id"] = event.tool_id
        payload["action"] = event.text
        payload["args"] = event.tool_args
    await ws.send_json(payload)
