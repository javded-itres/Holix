"""Profile store for autonomous bots. One JSON file, no profile rewrite."""

from __future__ import annotations

import json
import os
import re
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_RESERVED = frozenset({"main", "default", "inherit", "parent"})
_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()
_DEFAULT_SCHEDULE = "*/15 * * * *"


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def slug_name(value: str) -> str:
    """Stable id for a bot. Letters may be Cyrillic. Spaces become hyphens."""
    text = (value or "").strip().lower()
    text = re.sub(r"\s+", "-", text)
    text = re.sub(r"[^\w\-]+", "", text, flags=re.UNICODE)
    text = re.sub(r"-{2,}", "-", text).strip("-_")[:48]
    if not text or text in _RESERVED:
        raise ValueError(f"Invalid bot name: {value!r}")
    return text


def slug_group(value: str) -> str:
    """Group label. Empty means the bot works alone."""
    text = (value or "").strip().lower()
    if not text:
        return ""
    text = re.sub(r"\s+", "-", text)
    text = re.sub(r"[^\w\-]+", "", text, flags=re.UNICODE)
    text = re.sub(r"-{2,}", "-", text).strip("-_")[:48]
    return text


def normalize_workspace(value: str) -> str:
    """Absolute folder for one bot. Empty means the profile workspace."""
    raw = (value or "").strip()
    if not raw:
        return ""
    try:
        path = Path(raw).expanduser().resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        raise ValueError(f"Working directory is not a folder: {value}") from exc
    if not path.is_dir():
        raise ValueError(f"Working directory is not a folder: {value}")
    return str(path)


def bot_folder(bot: dict[str, Any] | None) -> str:
    """Stored folder when it still exists. A missing path does not stop the bot."""
    if not bot:
        return ""
    raw = str(bot.get("workspace") or "").strip()
    if not raw:
        return ""
    try:
        return normalize_workspace(raw)
    except ValueError:
        return ""


def bot_agent(bot: dict[str, Any] | None) -> str:
    """Agents-tab slug this bot runs as. Empty means the main dialogue agent."""
    if not bot:
        return ""
    return str(bot.get("agent") or "").strip().lower()


def normalize_agent(value: str, *, profile: str) -> str:
    """Known sub-agent name, or empty for the main agent."""
    key = (value or "").strip().lower()
    if not key:
        return ""
    from core.subagents.registry import list_available_subagents

    known = {
        str(item.get("name") or "").strip().lower()
        for item in list_available_subagents(profile=profile)
    }
    if key not in known:
        names = ", ".join(sorted(name for name in known if name))
        raise ValueError(f"Unknown agent '{value}'. Available: {names}")
    return key


_OFF_SCHEDULE = frozenset(
    {"off", "none", "manual", "disabled", "вызов", "по вызову", "по-вызову", "без расписания"}
)


def normalize_schedule(value: str) -> str:
    """Cron expression. Empty becomes every 15 minutes. ``off`` stores no schedule."""
    raw = (value or "").strip()
    if raw.lower() in _OFF_SCHEDULE:
        return ""
    if not raw:
        return _DEFAULT_SCHEDULE
    from core.cron.schedule_parse import parse_schedule_to_cron

    return parse_schedule_to_cron(raw)


def _lock_for(path: Path) -> threading.Lock:
    key = str(path)
    with _LOCKS_GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _LOCKS[key] = lock
        return lock


class BotStore:
    """``{profile}/data/bots.json``."""

    def __init__(self, profile: str) -> None:
        from core.profile.names import profile_dir_for_name

        self.profile = (profile or "default").strip() or "default"
        self.path = profile_dir_for_name(self.profile) / "data" / "bots.json"

    def list_bots(self) -> list[dict[str, Any]]:
        with _lock_for(self.path):
            bots = self._read()
        bots.sort(key=lambda row: str(row.get("updated_at") or ""), reverse=True)
        return bots

    def get(self, name: str) -> dict[str, Any] | None:
        try:
            key = slug_name(name)
        except ValueError:
            return None
        for row in self.list_bots():
            if row.get("id") == key:
                return row
        return None

    def upsert(
        self,
        name: str,
        brief: str,
        *,
        schedule: str = "",
        group: str = "",
        start: bool | None = None,
        workspace: str | None = None,
        agent: str | None = None,
        keep_id: str = "",
    ) -> dict[str, Any]:
        """Create or update. ``start=None`` keeps the previous running flag.

        ``workspace=None`` keeps the saved folder. An empty string clears it.
        ``agent=None`` keeps the saved agent. An empty string uses the main agent.
        ``keep_id`` renames that bot instead of creating a second one.
        """
        orders = (brief or "").strip()
        if not orders:
            raise ValueError("brief is required")
        label = (name or "").strip() or " ".join(orders.split()[:4])
        bot_id = slug_name(label)
        cron = normalize_schedule(schedule)
        label = slug_group(group)
        previous_key = ""
        if (keep_id or "").strip():
            try:
                previous_key = slug_name(keep_id)
            except ValueError:
                previous_key = ""
        with _lock_for(self.path):
            bots = self._read()
            previous = (
                next((row for row in bots if row.get("id") == previous_key), None)
                if previous_key
                else None
            )
            current = next((row for row in bots if row.get("id") == bot_id), None)
            if previous is not None and current is not None and previous is not current:
                raise ValueError(f"A bot named {bot_id!r} already exists")
            if previous is not None and current is None:
                previous["id"] = bot_id
                current = previous
            now = _now()
            if current is None:
                current = {
                    "id": bot_id,
                    "name": bot_id,
                    "created_at": now,
                    "run_count": 0,
                    "last_status": "",
                    "last_result": "",
                    "last_error": "",
                    "last_run_at": "",
                    "next_run_at": "",
                    "state": "stopped",
                    "workspace": "",
                    "agent": "",
                }
                bots.append(current)
            current["name"] = bot_id
            current["brief"] = orders
            current["schedule"] = cron
            current["group"] = label
            if not cron:
                current["state"] = "stopped"
                current["next_run_at"] = ""
            _, groups, _spaces, _phones = self._load()
            if label and label not in groups:
                groups.append(label)
            if workspace is not None:
                current["workspace"] = normalize_workspace(workspace)
            elif not str(current.get("workspace") or "").strip():
                current["workspace"] = ""
            if agent is not None:
                current["agent"] = normalize_agent(agent, profile=self.profile)
            elif not str(current.get("agent") or "").strip():
                current["agent"] = ""
            if start is True and cron:
                current["state"] = "running"
                current["next_run_at"] = now
            elif start is False:
                current["state"] = "stopped"
                current["next_run_at"] = ""
            current["updated_at"] = now
            self._write(bots, groups)
            return dict(current)

    def set_state(self, name: str, state: str) -> dict[str, Any] | None:
        bot_id = slug_name(name)
        running = state == "running"
        with _lock_for(self.path):
            bots = self._read()
            current = next((row for row in bots if row.get("id") == bot_id), None)
            if current is None:
                return None
            if running and not str(current.get("schedule") or "").strip():
                current["state"] = "stopped"
                current["next_run_at"] = ""
            else:
                current["state"] = "running" if running else "stopped"
                current["next_run_at"] = _now() if running else ""
            current["updated_at"] = _now()
            self._write(bots)
            return dict(current)

    def save_row(self, row: dict[str, Any]) -> None:
        bot_id = str(row.get("id") or "")
        if not bot_id:
            return
        with _lock_for(self.path):
            bots = self._read()
            replaced = False
            for index, current in enumerate(bots):
                if current.get("id") == bot_id:
                    bots[index] = dict(row)
                    replaced = True
                    break
            if not replaced:
                bots.append(dict(row))
            self._write(bots)

    def list_groups(self) -> list[str]:
        """Saved groups, then any group a bot still uses."""
        with _lock_for(self.path):
            bots, groups, _spaces, _phones = self._load()
        found = list(groups)
        for row in bots:
            label = str(row.get("group") or "")
            if label and label not in found:
                found.append(label)
        return found

    def save_group(self, name: str) -> str:
        """Remember a group before any bot joins it."""
        label = slug_group(name)
        if not label:
            raise ValueError("group name is required")
        with _lock_for(self.path):
            bots, groups, _spaces, _phones = self._load()
            if label not in groups:
                groups.append(label)
                self._write(bots, groups)
        return label

    def set_group_workspace(self, name: str, workspace: str, *, phone: bool = False) -> str:
        """Shared folder for a group chat. Empty clears it.

        A phone folder is not a directory on this computer. It is stored as
        the user picked it and the model reaches the files through the phone.
        """
        label = slug_group(name)
        if not label:
            raise ValueError("group name is required")
        if phone:
            folder = (workspace or "").strip()
        else:
            folder = normalize_workspace(workspace)
        with _lock_for(self.path):
            bots, groups, spaces, phones = self._load()
            if folder:
                spaces[label] = folder
                if phone:
                    phones[label] = True
                else:
                    phones.pop(label, None)
            else:
                spaces.pop(label, None)
                phones.pop(label, None)
            self._write(bots, groups, spaces, phones)
        return folder

    def group_workspace_info(self, name: str) -> tuple[str, bool]:
        """Usable shared folder and whether it stays on the phone.

        A desktop path that no longer exists is empty, so the chat can fall
        back to each bot's own folder.
        """
        label = slug_group(name)
        if not label:
            return "", False
        with _lock_for(self.path):
            _bots, _groups, spaces, phones = self._load()
        raw = str(spaces.get(label) or "").strip()
        if not raw:
            return "", False
        if phones.get(label):
            return raw, True
        try:
            return normalize_workspace(raw), False
        except ValueError:
            return "", False

    def list_group_workspaces(self) -> dict[str, str]:
        """Folders the group chat can still use, keyed by group slug."""
        with _lock_for(self.path):
            _bots, _groups, spaces, phones = self._load()
        found: dict[str, str] = {}
        for label, raw in spaces.items():
            if phones.get(label):
                text = str(raw or "").strip()
                if text:
                    found[label] = text
                continue
            try:
                folder = normalize_workspace(str(raw or ""))
            except ValueError:
                continue
            if folder:
                found[label] = folder
        return found

    def remove_group(self, name: str) -> bool:
        """Drop a group. Bots that were in it stay, without a group."""
        label = slug_group(name)
        if not label:
            return False
        with _lock_for(self.path):
            bots, groups, spaces, phones = self._load()
            used = any(str(row.get("group") or "") == label for row in bots)
            if label not in groups and not used and label not in spaces:
                return False
            for row in bots:
                if str(row.get("group") or "") == label:
                    row["group"] = ""
            spaces.pop(label, None)
            phones.pop(label, None)
            self._write(bots, [item for item in groups if item != label], spaces, phones)
        return True

    def remove(self, name: str) -> bool:
        try:
            bot_id = slug_name(name)
        except ValueError:
            return False
        with _lock_for(self.path):
            bots = self._read()
            kept = [row for row in bots if row.get("id") != bot_id]
            if len(kept) == len(bots):
                return False
            self._write(kept)
            return True

    def _read(self) -> list[dict[str, Any]]:
        return self._load()[0]

    def _load(self) -> tuple[list[dict[str, Any]], list[str], dict[str, str], dict[str, bool]]:
        if not self.path.is_file():
            return [], [], {}, {}
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return [], [], {}, {}
        if not isinstance(payload, dict):
            return [], [], {}, {}
        rows = payload.get("bots")
        bots = (
            [dict(row) for row in rows if isinstance(row, dict) and row.get("id")]
            if isinstance(rows, list)
            else []
        )
        groups: list[str] = []
        raw_groups = payload.get("groups")
        if isinstance(raw_groups, list):
            for item in raw_groups:
                label = slug_group(str(item))
                if label and label not in groups:
                    groups.append(label)
        spaces: dict[str, str] = {}
        raw_spaces = payload.get("group_workspaces")
        if isinstance(raw_spaces, dict):
            for key, value in raw_spaces.items():
                label = slug_group(str(key))
                folder = str(value or "").strip()
                if label and folder:
                    spaces[label] = folder
        phones: dict[str, bool] = {}
        raw_phones = payload.get("group_workspace_phone")
        if isinstance(raw_phones, dict):
            for key, value in raw_phones.items():
                label = slug_group(str(key))
                if label and value and label in spaces:
                    phones[label] = True
        return bots, groups, spaces, phones

    def _write(
        self,
        bots: list[dict[str, Any]],
        groups: list[str] | None = None,
        workspaces: dict[str, str] | None = None,
        phones: dict[str, bool] | None = None,
    ) -> None:
        if groups is None or workspaces is None or phones is None:
            _bots, loaded_groups, loaded_spaces, loaded_phones = self._load()
            if groups is None:
                groups = loaded_groups
            if workspaces is None:
                workspaces = loaded_spaces
            if phones is None:
                phones = loaded_phones
        self.path.parent.mkdir(parents=True, exist_ok=True)
        blob = json.dumps(
            {
                "version": 1,
                "bots": bots,
                "groups": groups,
                "group_workspaces": workspaces,
                "group_workspace_phone": phones,
            },
            ensure_ascii=False,
            indent=2,
        )
        temporary = self.path.with_suffix(".json.tmp")
        temporary.write_text(blob + "\n", encoding="utf-8")
        os.replace(temporary, self.path)
