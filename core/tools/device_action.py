"""Ask the Holix app on this phone or Mac to use the device."""

from __future__ import annotations

import json
from typing import Any

from core.tools.base import BaseTool

_ACTIONS = ("call", "sms", "camera", "photo", "contacts", "notify", "location", "share", "open")


class DeviceActionTool(BaseTool):
    """Place a call, take a photo, or read a contact on the connected device."""

    def __init__(self) -> None:
        super().__init__()
        self.name = "device_action"
        self.description = (
            "Use the Holix app on the phone or Mac that is in this live dialogue. "
            "Actions: call, sms, camera, photo, contacts, notify, location, share, open. "
            "call and sms need number. notify and share need text. open needs url. "
            "contacts may use query. The person confirms the action on the device."
        )
        self.risk_level = "high"
        self.parameters = {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": list(_ACTIONS)},
                "number": {"type": "string"},
                "text": {"type": "string"},
                "query": {"type": "string"},
                "url": {"type": "string"},
            },
            "required": ["action"],
        }

    async def execute(self, **kwargs: Any) -> str:
        action = str(kwargs.get("action") or "").strip().lower()
        if action not in _ACTIONS:
            return "Неизвестное действие устройства."
        from core.voice.session_scope import current_voice_session

        session = current_voice_session()
        request = getattr(session, "request_device", None)
        if request is None:
            return "Это действие работает в приложении Holix, пока открыт диалог."
        payload = {
            key: str(kwargs.get(key) or "").strip()
            for key in ("number", "text", "query", "url")
            if str(kwargs.get(key) or "").strip()
        }
        result = await request(action, payload)
        return str(result)[:4000]


def device_args(raw: str) -> dict[str, str]:
    """Parse the JSON object sent with a device request."""
    try:
        loaded = json.loads(raw or "{}")
    except ValueError:
        return {}
    if not isinstance(loaded, dict):
        return {}
    return {str(key): str(value) for key, value in loaded.items()}
