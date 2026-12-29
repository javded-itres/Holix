"""Hermes-compatible /api/sessions endpoints."""

from __future__ import annotations

import json

from core.security.permissions import PermissionChecker
from dishka.integrations.fastapi import DishkaRoute, FromDishka
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

from api.deps import (
    ensure_resource_profile,
    resolve_profile_name,
    verify_api_key,
)
from api.di import (
    GatewayLocks,
    HostProfileName,
    ProfileAgentRegistry,
    SessionsStore,
)
from api.errors import _SSE_ERROR_CHUNK, sse_streaming_response
from api.schemas.hermes import SessionChatRequest, SessionCreateRequest, SessionPatchRequest
from api.services.content_parts import (
    UnsupportedContentTypeError,
    enrich_with_vision_descriptions,
    parse_content_parts,
)
from api.services.path_visibility import gateway_agent_path_visibility

router = APIRouter(prefix="/api/sessions", tags=["sessions"], route_class=DishkaRoute)


def _profile(
    x_holix_profile: str | None,
    x_hermes_profile: str | None,
    body_profile: str | None = None,
    *,
    host_profile: str = "default",
) -> str:
    from api.deps import _header_alias

    return resolve_profile_name(
        header_profile=_header_alias(x_holix_profile, x_hermes_profile) or body_profile,
        model=None,
        host_profile=host_profile or "default",
    )


def _require_session(
    store,
    session_id: str,
    expected_profile: str,
):
    session = store.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    ensure_resource_profile(session.profile, expected_profile)
    return session


class AttentionSettingsBody(BaseModel):
    enabled: bool


class AttentionDecisionBody(BaseModel):
    action: str
    choice: str = ""


class AttentionFactsBody(BaseModel):
    app: str = ""
    title: str = ""
    paths: list[str] = []
    locked: bool = False


@router.get("/attention")
async def attention_feed(
    store: FromDishka[SessionsStore],
    host_profile: FromDishka[HostProfileName],
    registry: FromDishka[ProfileAgentRegistry],
    key_info: dict = Depends(verify_api_key),
    x_holix_profile: str | None = Header(None),
    x_hermes_profile: str | None = Header(None),
):
    """Pending advice for the current profile. Other profiles are not listed."""
    from core.attention.collect import collect_episodes, open_book

    profile = _profile(x_holix_profile, x_hermes_profile, host_profile=str(host_profile))
    book = open_book(profile)
    sessions = store.list(profile=profile, limit=100)
    agent = None
    try:
        agent = await registry.get_agent(profile)
    except Exception:
        agent = None
    episodes = collect_episodes(profile, sessions, agent, book)
    fresh = {item for item in book.just_shown}
    if fresh:
        from core.attention.deliver import deliver_episodes

        pending = [episode for episode in episodes if str(episode.get("id") or "") in fresh]
        try:
            await deliver_episodes(profile, pending)
        except Exception:
            import logging

            logging.getLogger(__name__).debug("advice delivery failed", exc_info=True)
    return {"enabled": book.enabled, "profile": profile, "episodes": episodes}


@router.post("/attention/settings")
async def attention_settings(
    body: AttentionSettingsBody,
    host_profile: FromDishka[HostProfileName],
    key_info: dict = Depends(verify_api_key),
    x_holix_profile: str | None = Header(None),
    x_hermes_profile: str | None = Header(None),
):
    from core.attention.collect import open_book

    profile = _profile(x_holix_profile, x_hermes_profile, host_profile=str(host_profile))
    book = open_book(profile)
    book.set_enabled(body.enabled)
    return {"enabled": book.enabled, "profile": profile}


@router.get("/attention/watch")
async def attention_watch(
    host_profile: FromDishka[HostProfileName],
    key_info: dict = Depends(verify_api_key),
    x_holix_profile: str | None = Header(None),
    x_hermes_profile: str | None = Header(None),
):
    """Folders pinned to this profile. Desktop watches only these."""
    from core.attention.desktop_facts import pinned_directories

    profile = _profile(x_holix_profile, x_hermes_profile, host_profile=str(host_profile))
    return {"profile": profile, "roots": pinned_directories(profile)}


@router.post("/attention/facts")
async def attention_facts(
    body: AttentionFactsBody,
    host_profile: FromDishka[HostProfileName],
    key_info: dict = Depends(verify_api_key),
    x_holix_profile: str | None = Header(None),
    x_hermes_profile: str | None = Header(None),
):
    """Store a desktop fact for this profile. It is not written into a session."""
    from core.attention.desktop_facts import note_desktop_facts

    profile = _profile(x_holix_profile, x_hermes_profile, host_profile=str(host_profile))
    return note_desktop_facts(
        profile,
        app=body.app,
        title=body.title,
        paths=body.paths,
        locked=body.locked,
    )


@router.post("/attention/{episode_id}")
async def attention_decide(
    episode_id: str,
    body: AttentionDecisionBody,
    store: FromDishka[SessionsStore],
    host_profile: FromDishka[HostProfileName],
    registry: FromDishka[ProfileAgentRegistry],
    key_info: dict = Depends(verify_api_key),
    x_holix_profile: str | None = Header(None),
    x_hermes_profile: str | None = Header(None),
):
    """Accept writes the choice into the session. Reject writes nothing."""
    from core.attention.collect import find_episode, open_book

    profile = _profile(x_holix_profile, x_hermes_profile, host_profile=str(host_profile))
    book = open_book(profile)
    sessions = store.list(profile=profile, limit=100)
    agent = None
    try:
        agent = await registry.get_agent(profile)
    except Exception:
        agent = None
    episode = find_episode(profile, sessions, agent, episode_id)
    if episode is None:
        raise HTTPException(status_code=404, detail="Advice not found")
    try:
        result = book.apply(episode, body.action, body.choice)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    from core.attention.preview import release_preview

    release_preview(episode_id, body.action, body.choice)
    if result.get("written") and agent is not None:
        conversation_id = str(result.get("conversation_id") or episode.get("conversation_id") or "")
        if conversation_id:
            try:
                await agent.memory.save_message(
                    conversation_id,
                    "user",
                    str(result.get("text") or ""),
                    {"type": "advice", "id": episode_id},
                )
            except Exception:
                result["written"] = False
    return result


@router.get("")
async def list_sessions(
    store: FromDishka[SessionsStore],
    host_profile: FromDishka[HostProfileName],
    limit: int = 50,
    offset: int = 0,
    source: str = "all",
    include_children: bool = True,
    key_info: dict = Depends(verify_api_key),
    x_holix_profile: str | None = Header(None),
    x_hermes_profile: str | None = Header(None),
):
    profile = _profile(x_holix_profile, x_hermes_profile, host_profile=str(host_profile))
    sessions = store.list(
        profile=profile,
        limit=limit,
        offset=offset,
        source=source,
        include_children=include_children,
    )
    return {"sessions": [s.to_dict() for s in sessions], "count": len(sessions)}


@router.post("")
async def create_session(
    store: FromDishka[SessionsStore],
    host_profile: FromDishka[HostProfileName],
    body: SessionCreateRequest,
    key_info: dict = Depends(verify_api_key),
    x_holix_profile: str | None = Header(None),
    x_hermes_profile: str | None = Header(None),
):
    profile = _profile(
        x_holix_profile, x_hermes_profile, body.profile, host_profile=str(host_profile)
    )
    session = store.create(profile=profile, title=body.title, source=body.source or "api")
    return session.to_dict()


@router.get("/{session_id}")
async def get_session(
    store: FromDishka[SessionsStore],
    host_profile: FromDishka[HostProfileName],
    session_id: str,
    key_info: dict = Depends(verify_api_key),
    x_holix_profile: str | None = Header(None),
    x_hermes_profile: str | None = Header(None),
):
    profile = _profile(x_holix_profile, x_hermes_profile, host_profile=str(host_profile))
    session = _require_session(store, session_id, profile)
    return session.to_dict()


@router.patch("/{session_id}")
async def patch_session(
    store: FromDishka[SessionsStore],
    host_profile: FromDishka[HostProfileName],
    session_id: str,
    body: SessionPatchRequest,
    key_info: dict = Depends(verify_api_key),
    x_holix_profile: str | None = Header(None),
    x_hermes_profile: str | None = Header(None),
):
    profile = _profile(x_holix_profile, x_hermes_profile, host_profile=str(host_profile))
    _require_session(store, session_id, profile)
    session = store.update(
        session_id,
        title=body.title,
        end_reason=body.end_reason,
    )
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return session.to_dict()


@router.delete("/{session_id}")
async def delete_session(
    store: FromDishka[SessionsStore],
    host_profile: FromDishka[HostProfileName],
    session_id: str,
    key_info: dict = Depends(verify_api_key),
    x_holix_profile: str | None = Header(None),
    x_hermes_profile: str | None = Header(None),
):
    profile = _profile(x_holix_profile, x_hermes_profile, host_profile=str(host_profile))
    _require_session(store, session_id, profile)
    if not store.delete(session_id):
        raise HTTPException(status_code=404, detail="Session not found")
    return {"deleted": True, "id": session_id}


@router.get("/{session_id}/messages")
async def session_messages(
    store: FromDishka[SessionsStore],
    host_profile: FromDishka[HostProfileName],
    registry: FromDishka[ProfileAgentRegistry],
    session_id: str,
    limit: int = 50,
    key_info: dict = Depends(verify_api_key),
    x_holix_profile: str | None = Header(None),
    x_hermes_profile: str | None = Header(None),
):
    profile = _profile(x_holix_profile, x_hermes_profile, host_profile=str(host_profile))
    session = _require_session(store, session_id, profile)
    agent = await registry.get_agent(session.profile)
    messages = await agent.get_conversation_history(session.conversation_id, limit)
    return {"session_id": session_id, "messages": messages, "count": len(messages)}


@router.post("/{session_id}/fork")
async def fork_session(
    store: FromDishka[SessionsStore],
    host_profile: FromDishka[HostProfileName],
    session_id: str,
    body: SessionCreateRequest,
    key_info: dict = Depends(verify_api_key),
    x_holix_profile: str | None = Header(None),
    x_hermes_profile: str | None = Header(None),
):
    profile = _profile(x_holix_profile, x_hermes_profile, host_profile=str(host_profile))
    _require_session(store, session_id, profile)
    child = store.fork(session_id, title=body.title)
    if child is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return child.to_dict()


@router.post("/{session_id}/chat")
async def session_chat(
    store: FromDishka[SessionsStore],
    host_profile: FromDishka[HostProfileName],
    registry: FromDishka[ProfileAgentRegistry],
    locks: FromDishka[GatewayLocks],
    session_id: str,
    body: SessionChatRequest,
    key_info: dict = Depends(verify_api_key),
    x_holix_profile: str | None = Header(None),
    x_hermes_profile: str | None = Header(None),
):
    profile = _profile(x_holix_profile, x_hermes_profile, host_profile=str(host_profile))
    session = _require_session(store, session_id, profile)
    checker = PermissionChecker(key_info["permissions"])
    if not checker.can_read():
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    try:
        parsed = parse_content_parts(body.input)
    except UnsupportedContentTypeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    user_input = await enrich_with_vision_descriptions(parsed, profile=session.profile)
    if not user_input:
        raise HTTPException(status_code=400, detail="input is required")

    agent = await registry.get_agent(session.profile)
    async with locks.agent_request:
        with gateway_agent_path_visibility(agent, key_info):
            output = await agent.run(
                user_input=user_input,
                conversation_id=session.conversation_id,
            )
    store.update(session_id)
    return {
        "session_id": session_id,
        "output": output,
        "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
    }


@router.post("/{session_id}/chat/stream")
async def session_chat_stream(
    store: FromDishka[SessionsStore],
    host_profile: FromDishka[HostProfileName],
    registry: FromDishka[ProfileAgentRegistry],
    locks: FromDishka[GatewayLocks],
    session_id: str,
    body: SessionChatRequest,
    key_info: dict = Depends(verify_api_key),
    x_holix_profile: str | None = Header(None),
    x_hermes_profile: str | None = Header(None),
):
    from core.loop_streaming import StreamingAgentLoop

    profile = _profile(x_holix_profile, x_hermes_profile, host_profile=str(host_profile))
    session = _require_session(store, session_id, profile)
    try:
        parsed = parse_content_parts(body.input)
    except UnsupportedContentTypeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    user_input = await enrich_with_vision_descriptions(parsed, profile=session.profile)
    if not user_input:
        raise HTTPException(status_code=400, detail="input is required")

    agent = await registry.get_agent(session.profile)
    streaming_loop = StreamingAgentLoop(agent)

    async def generate():
        try:
            async with locks.agent_request:
                with gateway_agent_path_visibility(agent, key_info):
                    async for chunk in streaming_loop.run_conversation_stream(
                        user_input=user_input,
                        conversation_id=session.conversation_id,
                    ):
                        yield chunk
            yield f"data: {json.dumps({'type': 'run.completed', 'session_id': session_id})}\n\n"
        except Exception:
            yield _SSE_ERROR_CHUNK

    return sse_streaming_response(generate())
