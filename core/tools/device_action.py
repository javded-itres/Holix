"""Ask the Holix app on this phone or Mac to use the device."""

from __future__ import annotations

import json
from typing import Any

from core.tools.base import BaseTool

_ACTIONS = (
    "call",
    "sms",
    "camera",
    "photo",
    "contacts",
    "notify",
    "location",
    "share",
    "open",
    "files",
    "calendar",
    "mail",
)
_FIELDS = (
    "number",
    "text",
    "query",
    "url",
    "op",
    "path",
    "title",
    "start",
    "end",
    "notes",
    "to",
)


class DeviceActionTool(BaseTool):
    """Place a call, take a photo, or read a contact on the connected device."""

    def __init__(self) -> None:
        super().__init__()
        self.name = "device_action"
        self.description = (
            "Use the Holix app on the phone or Mac that is in this live dialogue. "
            "Actions: call, sms, camera, photo, contacts, notify, location, share, open, files, "
            "calendar, mail. "
            "call and sms need number. notify and share need text. open needs url. "
            "files lists, searches, reads, and writes files on the phone or Mac. "
            "A folder picked on the phone stays on the phone and is not uploaded. "
            "files needs op: roots, list, search, read, write, preview, or open. "
            "list, read, preview, and open need path. "
            "search needs path and query. It matches the file name, then text in small text files. "
            "write needs path and text. contacts may use query. "
            "calendar op is list or add. It uses the system calendar on the iPhone and on the Mac "
            "after the person allows it. query filters the title. text is how many days ahead, default 14. "
            "add needs title and start as YYYY-MM-DDTHH:MM. end and notes are optional. "
            "On iPhone the person saves the event in the system sheet. On Mac it is saved after permission. "
            "mail op is send or open. send opens the system Mail composer with to, title as the subject, "
            "and text as the body. The person taps Send. open opens the Mail app. "
            "Apple does not let an app read the Mail inbox, Messages, or the SMS inbox. "
            "The person confirms the action on the device."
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
                "op": {
                    "type": "string",
                    "enum": [
                        "roots",
                        "list",
                        "search",
                        "read",
                        "write",
                        "preview",
                        "open",
                        "add",
                        "send",
                    ],
                },
                "path": {"type": "string"},
                "title": {"type": "string"},
                "start": {"type": "string"},
                "end": {"type": "string"},
                "notes": {"type": "string"},
                "to": {"type": "string"},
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
            for key in _FIELDS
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
