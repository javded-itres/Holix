"""Find channel packages. Core does not import a concrete messenger."""

from __future__ import annotations

import logging
from typing import Any

from core.channels.contract import Channel

logger = logging.getLogger(__name__)

CHANNEL_ENTRYPOINT_GROUP = "holix.channels"


def _is_channel_instance(obj: Any) -> bool:
    """True for ``core.channels.Channel`` and for ``holix_sdk.channels.Channel``."""
    if isinstance(obj, Channel):
        return True
    name = getattr(obj, "name", None)
    if not isinstance(name, str):
        return False
    return (
        getattr(obj, "transport", None) is not None
        and callable(getattr(obj, "send", None))
        and callable(getattr(obj, "run", None))
        and callable(getattr(obj, "expected_secret", None))
    )


def _as_channel(obj: Any, *, label: str) -> Channel | None:
    if isinstance(obj, type):
        obj = obj()
    elif callable(obj) and not _is_channel_instance(obj):
        obj = obj()
    if not _is_channel_instance(obj):
        logger.warning("channel %s did not return a Channel", label)
        return None
    if not (obj.name or "").strip():
        logger.warning("channel %s has an empty name", label)
        return None
    return obj


def channels_from_extensions(extensions: list[Any]) -> list[Channel]:
    """Collect channels from objects that implement ``register_channels``."""
    found: list[Channel] = []
    seen: set[str] = set()
    for ext in extensions:
        reg = getattr(ext, "register_channels", None)
        if not callable(reg):
            continue
        bucket: list[Any] = []
        try:
            reg(bucket)
        except Exception:
            logger.exception(
                "register_channels failed for %s",
                getattr(ext, "name", type(ext).__name__),
            )
            continue
        label = str(getattr(ext, "name", type(ext).__name__))
        for item in bucket:
            channel = item if _is_channel_instance(item) else _as_channel(item, label=label)
            if channel is None or channel.name in seen:
                continue
            seen.add(channel.name)
            found.append(channel)
    return found


def discover_channels() -> list[Channel]:
    """Entry point ``holix.channels`` plus host ``register_channels``."""
    from core.extensions.registry import _entry_points_for_group, discover_extensions

    found = channels_from_extensions(discover_extensions())
    seen = {channel.name for channel in found}
    for ep in sorted(_entry_points_for_group(CHANNEL_ENTRYPOINT_GROUP), key=lambda item: item.name):
        try:
            loaded = ep.load()
            channel = _as_channel(loaded, label=ep.name)
        except Exception:
            logger.exception("failed to load channel entry point %s", ep.name)
            continue
        if channel is None or channel.name in seen:
            continue
        seen.add(channel.name)
        found.append(channel)
    return found
