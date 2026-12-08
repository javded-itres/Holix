"""Example channel: HTTP in, the shared Holix turn out.

Copy this package, change ``name``, and implement ``send`` for Slack,
Discord, or another network. Do not add the channel to Holix core.
"""

from __future__ import annotations

from holix_sdk.channels import Channel, ChannelReply, Transport


class EchoChannel(Channel):
    """Built-in HTTP route ``POST /v1/channels/echo``."""

    name = "echo"
    transport = Transport.HTTP
    description = "Reference HTTP channel. Replies are also kept in memory."
    shared_secret_env = "HOLIX_ECHO_CHANNEL_TOKEN"

    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    async def send(self, peer_id: str, reply: ChannelReply) -> None:
        self.sent.append((peer_id, reply.text))


def get_channel() -> EchoChannel:
    return EchoChannel()
