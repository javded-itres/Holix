"""Built-in HTTP, SSE, WebSocket, and gRPC adapters for a channel package."""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from typing import Any

from core.channels.contract import Channel, InboundMessage, Transport
from fastapi import WebSocket
from fastapi.websockets import WebSocketDisconnect

logger = logging.getLogger(__name__)

_TOKEN_HEADER = "x-holix-channel-token"


def _payload(body: dict[str, Any]) -> InboundMessage:
    return InboundMessage(
        peer_id=str(body.get("peer_id") or ""),
        text=str(body.get("text") or body.get("message") or ""),
        user_id=str(body.get("user_id") or ""),
        metadata=dict(body.get("metadata") or {}),
    )


def _authorized(channel: Channel, headers: Any) -> bool:
    expected = channel.expected_secret()
    if not expected:
        return True
    sent = ""
    if headers is not None:
        sent = str(headers.get(_TOKEN_HEADER) or headers.get("X-Holix-Channel-Token") or "")
    return sent.strip() == expected


def mount_builtin(app: Any, channel: Channel, binding: Any) -> None:
    """Attach the channel's transport to a FastAPI app. gRPC is not HTTP."""
    if not channel.mount_builtin or channel.transport is Transport.GRPC:
        return
    from fastapi import APIRouter, Header, HTTPException
    from fastapi.responses import StreamingResponse

    router = APIRouter(prefix=f"/v1/channels/{channel.name}", tags=[f"channel:{channel.name}"])

    def _check(token: str | None) -> None:
        if channel.expected_secret() and (token or "").strip() != channel.expected_secret():
            raise HTTPException(status_code=401, detail="Invalid channel token")

    @router.get("/commands")
    async def commands(x_holix_channel_token: str | None = Header(default=None)) -> dict[str, Any]:
        _check(x_holix_channel_token)
        return {
            "channel": channel.name,
            "transport": channel.transport.value,
            "commands": [
                {"command": name, "description": desc} for name, desc in binding.commands()
            ],
        }

    if channel.transport is Transport.HTTP:

        @router.post("")
        async def post_message(
            body: dict[str, Any],
            x_holix_channel_token: str | None = Header(default=None),
        ) -> dict[str, Any]:
            _check(x_holix_channel_token)
            reply = await binding.handle(_payload(body))
            return {"text": reply.text, "files": reply.files}

    elif channel.transport is Transport.SSE:

        @router.post("/stream")
        async def stream_message(
            body: dict[str, Any],
            x_holix_channel_token: str | None = Header(default=None),
        ) -> StreamingResponse:
            _check(x_holix_channel_token)

            async def events() -> AsyncIterator[bytes]:
                reply = await binding.handle(_payload(body))
                chunk = json.dumps({"type": "content", "text": reply.text, "files": reply.files})
                yield f"data: {chunk}\n\n".encode()
                yield b'data: {"type": "done"}\n\n'

            return StreamingResponse(events(), media_type="text/event-stream")

    elif channel.transport is Transport.WEBSOCKET:

        @router.websocket("/ws")
        async def socket(ws: WebSocket) -> None:
            if not _authorized(channel, ws.headers):
                await ws.close(code=4401)
                return
            await ws.accept()
            try:
                while True:
                    raw = await ws.receive_text()
                    try:
                        body = json.loads(raw)
                    except json.JSONDecodeError:
                        await ws.send_json({"text": "invalid json", "files": []})
                        continue
                    reply = await binding.handle(_payload(body))
                    await ws.send_json({"text": reply.text, "files": reply.files})
            except WebSocketDisconnect:
                return

    app.include_router(router)


async def unary_post(binding: Any, payload: dict[str, Any]) -> dict[str, Any]:
    """gRPC ``Post`` body. Works without the grpc package."""
    reply = await binding.handle(_payload(payload))
    return {"text": reply.text, "files": list(reply.files)}


async def serve_grpc(channel: Channel, binding: Any) -> Any:
    """Listen for ``holix.channels.v1.Channel/Post`` as raw JSON bytes."""
    bind = (channel.grpc_bind or "").strip()
    if not bind:
        raise RuntimeError(f"channel {channel.name} transport is grpc but grpc_bind is empty")
    try:
        import grpc
        import grpc.aio
    except ImportError as exc:
        raise RuntimeError(
            "gRPC channels need the grpcio package installed in the Holix environment"
        ) from exc

    async def rpc(request: bytes, context: Any) -> bytes:
        del context
        try:
            payload = json.loads(request.decode() or "{}")
        except json.JSONDecodeError:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        body = await unary_post(binding, payload)
        return json.dumps(body).encode()

    server = grpc.aio.server()
    handler = grpc.unary_unary_rpc_method_handler(
        rpc,
        request_deserializer=lambda data: data,
        response_serializer=lambda data: data,
    )
    service = grpc.method_handlers_generic_handler(
        "holix.channels.v1.Channel",
        {"Post": handler},
    )
    server.add_generic_rpc_handlers((service,))
    server.add_insecure_port(bind)
    await server.start()
    logger.info("channel %s gRPC listening on %s", channel.name, bind)
    return server
