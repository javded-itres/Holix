"""Channel contract for messenger extensions.

A channel package implements :class:`Channel` and registers it. Holix runs
the turn, the shared slash commands, and the same agent tools. The package
does not import Telegram or MAX and does not edit core for each new network.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable


class Transport(StrEnum):
    """How the channel talks to Holix. The package picks one."""

    HTTP = "http"
    WEBSOCKET = "websocket"
    SSE = "sse"
    GRPC = "grpc"


@dataclass(slots=True)
class InboundMessage:
    """One user message, already decoded by the channel."""

    peer_id: str
    text: str
    user_id: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ChannelReply:
    """Text and files the user should see."""

    text: str = ""
    files: list[str] = field(default_factory=list)


@runtime_checkable
class ChannelBinding(Protocol):
    """Handle Holix gives the channel. The package calls ``handle``."""

    profile: str

    async def handle(self, message: InboundMessage) -> ChannelReply:
        """Run slash commands or an agent turn and return the reply."""
        ...

    def commands(self, locale: str | None = None) -> list[tuple[str, str]]:
        """Shared slash menu. The channel shows it; it does not reimplement it."""
        ...


class Channel:
    """Base for a Slack, Discord, or other package.

    Set ``name`` and ``transport``. Override ``send`` to push a reply on a
    socket-style network. HTTP, SSE, and WebSocket routes are mounted for you
    when ``mount_builtin`` is true. Override ``run`` for a private socket
    (Slack socket mode, a gRPC port, a Discord gateway).
    """

    name: str = ""
    transport: Transport = Transport.HTTP
    description: str = ""
    mount_builtin: bool = True
    #: Env var with a shared secret. Empty means the built-in route checks nothing.
    shared_secret_env: str = ""
    #: ``host:port`` for ``Transport.GRPC`` when the channel opens its own port.
    grpc_bind: str = ""

    def expected_secret(self) -> str:
        import os

        key = (self.shared_secret_env or "").strip()
        if not key:
            return ""
        return os.environ.get(key, "").strip()

    async def send(self, peer_id: str, reply: ChannelReply) -> None:
        """Push ``reply`` to ``peer_id``. Request/response routes may leave this empty."""
        return None

    async def run(self, binding: ChannelBinding) -> None:
        """Hold a private connection until cancelled. Default does nothing."""
        return None


def transport_name(channel: Any) -> str:
    """``http``, ``websocket``, ``sse``, or ``grpc``.

    A package may use ``holix_sdk.channels.Transport``. Compare the value,
    not the enum member.
    """
    transport = getattr(channel, "transport", "")
    value = getattr(transport, "value", transport)
    return str(value or "").strip().lower()
