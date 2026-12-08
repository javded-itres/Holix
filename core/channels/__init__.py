"""Plug-in chat channels. Packages import ``holix_sdk.channels``."""

from core.channels.contract import (
    Channel,
    ChannelBinding,
    ChannelReply,
    InboundMessage,
    Transport,
)
from core.channels.discovery import (
    CHANNEL_ENTRYPOINT_GROUP,
    channels_from_extensions,
    discover_channels,
)

__all__ = [
    "CHANNEL_ENTRYPOINT_GROUP",
    "Channel",
    "ChannelBinding",
    "ChannelReply",
    "InboundMessage",
    "Transport",
    "channels_from_extensions",
    "discover_channels",
]
