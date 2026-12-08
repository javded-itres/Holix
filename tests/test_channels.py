"""Channel packages share slash commands, tools, and the built-in transports."""

from __future__ import annotations

import json

import pytest
from core.channels import Channel, ChannelReply, InboundMessage, Transport, channels_from_extensions
from core.channels.contract import transport_name
from core.tools.execution_context import get_chat_delivery_bridge
from fastapi import FastAPI
from fastapi.testclient import TestClient


class MemoryChannel(Channel):
    name = "memory"
    transport = Transport.HTTP
    description = "test channel"

    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    async def send(self, peer_id: str, reply: ChannelReply) -> None:
        self.sent.append((peer_id, reply.text))


class ToolAgent:
    def __init__(self) -> None:
        self.seen: list[str] = []

    async def run(
        self, user_input: str, conversation_id: str, execution_mode: str | None = None
    ) -> str:
        del execution_mode
        self.seen.append(conversation_id)
        bridge = get_chat_delivery_bridge()
        assert bridge is not None
        await bridge.send_files(["/tmp/note.txt"], caption="note")
        return f"answer:{user_input}"


async def _factory(profile: str, conversation_id: str) -> ToolAgent:
    del profile, conversation_id
    return ToolAgent()


@pytest.mark.asyncio
async def test_slash_help_uses_shared_commands_without_an_agent() -> None:
    from cli.channels.service import ChannelService

    channel = MemoryChannel()
    service = ChannelService("default", agent_factory=_factory)
    service.add(channel)
    reply = await service.handle(channel, InboundMessage(peer_id="user-1", text="/help"))
    assert "/status" in reply.text
    assert "/new" in reply.text
    assert channel.sent[-1][0] == "user-1"
    assert service.host_for(channel, "user-1").agent is None


@pytest.mark.asyncio
async def test_free_text_runs_the_agent_and_can_send_files() -> None:
    from cli.channels.service import ChannelService

    channel = MemoryChannel()
    service = ChannelService("default", agent_factory=_factory)
    service.add(channel)
    reply = await service.handle(channel, InboundMessage(peer_id="user-1", text="hello"))
    assert "answer:hello" in reply.text
    assert "note" in reply.text
    assert reply.files == ["/tmp/note.txt"]


@pytest.mark.asyncio
async def test_new_session_changes_conversation_and_keeps_the_same_commands() -> None:
    from cli.channels.service import ChannelService

    seen: list[str] = []

    class RecordingAgent:
        async def run(
            self, user_input: str, conversation_id: str, execution_mode: str | None = None
        ) -> str:
            del user_input, execution_mode
            seen.append(conversation_id)
            return "ok"

    async def factory(profile: str, conversation_id: str) -> RecordingAgent:
        del profile, conversation_id
        return RecordingAgent()

    channel = MemoryChannel()
    service = ChannelService("default", agent_factory=factory)
    service.add(channel)
    await service.handle(channel, InboundMessage(peer_id="user-1", text="one"))
    await service.handle(channel, InboundMessage(peer_id="user-1", text="/new"))
    await service.handle(channel, InboundMessage(peer_id="user-1", text="two"))
    assert len(seen) == 2
    assert seen[0] != seen[1]
    assert seen[1].startswith(seen[0] + "_")


def test_sdk_shaped_channel_is_discovered_without_subclassing_core() -> None:
    class Slack:
        name = "slack"
        transport = type("T", (), {"value": "http"})()
        mount_builtin = True

        async def send(self, peer_id: str, reply: object) -> None:
            return None

        async def run(self, binding: object) -> None:
            return None

        def expected_secret(self) -> str:
            return ""

    class Desk:
        name = "desk"

        def register_channels(self, bucket: list) -> None:
            bucket.append(Slack())

    found = channels_from_extensions([Desk()])
    assert [item.name for item in found] == ["slack"]
    assert transport_name(found[0]) == "http"


def test_extension_register_channels_needs_no_core_edit() -> None:
    channel = MemoryChannel()

    class Desk:
        name = "desk"

        def register_channels(self, bucket: list) -> None:
            bucket.append(channel)

    found = channels_from_extensions([Desk()])
    assert [item.name for item in found] == ["memory"]


def test_http_sse_and_websocket_share_one_binding() -> None:
    from cli.channels.service import ChannelService

    class HttpChannel(MemoryChannel):
        name = "http-desk"
        transport = Transport.HTTP

    class SseChannel(MemoryChannel):
        name = "sse-desk"
        transport = Transport.SSE

    class SocketChannel(MemoryChannel):
        name = "ws-desk"
        transport = Transport.WEBSOCKET
        shared_secret_env = "HOLIX_TEST_CHANNEL_TOKEN"

    app = FastAPI()
    service = ChannelService("default", agent_factory=_factory)
    for channel in (HttpChannel(), SseChannel(), SocketChannel()):
        service.add(channel)
    service.mount(app)
    client = TestClient(app)

    http_reply = client.post("/v1/channels/http-desk", json={"peer_id": "u", "text": "/help"})
    assert http_reply.status_code == 200
    assert "/skills" in http_reply.json()["text"]

    sse = client.post("/v1/channels/sse-desk/stream", json={"peer_id": "u", "text": "/status"})
    assert sse.status_code == 200
    assert "text/event-stream" in sse.headers["content-type"]
    assert '"type": "done"' in sse.text
    assert "default" in sse.text

    import os

    from starlette.websockets import WebSocketDisconnect

    os.environ["HOLIX_TEST_CHANNEL_TOKEN"] = "secret"
    try:
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/v1/channels/ws-desk/ws"):
                pass
        with client.websocket_connect(
            "/v1/channels/ws-desk/ws",
            headers={"X-Holix-Channel-Token": "secret"},
        ) as ws:
            ws.send_text(json.dumps({"peer_id": "u", "text": "ping"}))
            body = ws.receive_json()
            assert "answer:ping" in body["text"]
    finally:
        os.environ.pop("HOLIX_TEST_CHANNEL_TOKEN", None)


@pytest.mark.asyncio
async def test_grpc_unary_uses_the_same_turn() -> None:
    from cli.channels.service import ChannelBindingImpl, ChannelService
    from cli.channels.transports import unary_post

    channel = MemoryChannel()
    channel.transport = Transport.GRPC
    service = ChannelService("default", agent_factory=_factory)
    service.add(channel)
    body = await unary_post(
        ChannelBindingImpl(service, channel),
        {"peer_id": "grpc-user", "text": "ping"},
    )
    assert "answer:ping" in body["text"]


def test_builtin_route_rejects_a_bad_channel_token(monkeypatch: pytest.MonkeyPatch) -> None:
    from cli.channels.service import ChannelService

    class Locked(MemoryChannel):
        name = "locked"
        shared_secret_env = "HOLIX_TEST_LOCKED_CHANNEL"

    monkeypatch.setenv("HOLIX_TEST_LOCKED_CHANNEL", "secret")
    app = FastAPI()
    service = ChannelService("default", agent_factory=_factory)
    service.add(Locked())
    service.mount(app)
    client = TestClient(app)
    denied = client.post("/v1/channels/locked", json={"peer_id": "u", "text": "/help"})
    assert denied.status_code == 401
    ok = client.post(
        "/v1/channels/locked",
        json={"peer_id": "u", "text": "/help"},
        headers={"X-Holix-Channel-Token": "secret"},
    )
    assert ok.status_code == 200
    commands = client.get(
        "/v1/channels/locked/commands",
        headers={"X-Holix-Channel-Token": "secret"},
    )
    names = {row["command"] for row in commands.json()["commands"]}
    assert "help" in names
    assert "new" in names
