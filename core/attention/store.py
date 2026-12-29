"""Accept and reject live beside the profile, not inside the session transcript."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any


def acceptance_text(episode: dict[str, Any], choice: str) -> str:
    """Line that may be written into the session after an accept."""
    label = ""
    wanted = (choice or "").strip()
    for option in episode.get("options") or []:
        if not isinstance(option, dict):
            continue
        if str(option.get("id") or "") == wanted or str(option.get("label") or "") == wanted:
            label = str(option.get("label") or wanted)
            break
    if not label:
        label = wanted or "Принять"
    text = str(episode.get("text") or "").strip()
    return f"Совет принят: {text}\nРешение: {label}"


class DecisionBook:
    """Pending, accepted, and rejected advice for a single profile."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self.enabled = False
        self.just_shown: list[str] = []
        self._decisions: dict[str, dict[str, Any]] = {}
        self._shown: dict[str, dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        if not self._path.exists():
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        self.enabled = bool(raw.get("enabled"))
        decisions = raw.get("decisions")
        shown = raw.get("shown")
        if isinstance(decisions, dict):
            self._decisions = {
                str(key): value for key, value in decisions.items() if isinstance(value, dict)
            }
        if isinstance(shown, dict):
            self._shown = {
                str(key): value for key, value in shown.items() if isinstance(value, dict)
            }

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "enabled": self.enabled,
            "decisions": self._decisions,
            "shown": self._shown,
        }
        self._path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)
        self._save()

    def state(self, episode_id: str) -> str:
        row = self._decisions.get(episode_id) or {}
        return str(row.get("state") or "")

    def was_shown(self, episode_id: str) -> bool:
        return episode_id in self._shown

    def shown_within(self, now: float, window: float) -> int:
        count = 0
        for row in self._shown.values():
            try:
                stamp = float(row.get("at") or 0)
            except (TypeError, ValueError):
                continue
            if now - stamp <= window:
                count += 1
        return count

    def session_shown_within(self, session_id: str, now: float, window: float) -> bool:
        for row in self._shown.values():
            if str(row.get("session_id") or "") != session_id:
                continue
            try:
                stamp = float(row.get("at") or 0)
            except (TypeError, ValueError):
                continue
            if now - stamp <= window:
                return True
        return False

    def mark_shown(self, episodes: list[dict[str, Any]], now: float | None = None) -> list[str]:
        stamp = time.time() if now is None else now
        fresh: list[str] = []
        changed = False
        for episode in episodes:
            episode_id = str(episode.get("id") or "")
            if not episode_id or episode_id in self._shown:
                continue
            self._shown[episode_id] = {
                "at": stamp,
                "session_id": str(episode.get("session_id") or ""),
                "episode": {
                    "id": episode_id,
                    "profile": str(episode.get("profile") or ""),
                    "session_id": str(episode.get("session_id") or ""),
                    "conversation_id": str(episode.get("conversation_id") or ""),
                    "kind": str(episode.get("kind") or ""),
                    "text": str(episode.get("text") or ""),
                    "options": list(episode.get("options") or []),
                    "state": "pending",
                },
            }
            fresh.append(episode_id)
            changed = True
        self.just_shown = fresh
        if changed:
            self._save()
        return fresh

    def pending_previews(self) -> list[dict[str, Any]]:
        """Tips that are holding an irreversible step until the person chooses."""
        rows: list[dict[str, Any]] = []
        for episode_id, row in self._shown.items():
            if not str(episode_id).startswith("preview:"):
                continue
            if self.state(episode_id) in {"accepted", "rejected"}:
                continue
            episode = row.get("episode")
            if isinstance(episode, dict):
                rows.append(episode)
        return rows

    def annotate_episode(self, episode_id: str, suffix: str) -> bool:
        """Mention a file on a tip that is still waiting. The session stays unchanged."""
        row = self._shown.get(episode_id) or {}
        episode = row.get("episode")
        extra = (suffix or "").strip()
        if not isinstance(episode, dict) or not extra:
            return False
        text = str(episode.get("text") or "").strip()
        if extra in text:
            return False
        episode["text"] = f"{text} {extra}".strip()
        self._save()
        return True

    def episode_for(self, episode_id: str) -> dict[str, Any] | None:
        row = self._shown.get(episode_id) or {}
        episode = row.get("episode")
        return episode if isinstance(episode, dict) else None

    def apply(self, episode: dict[str, Any], action: str, choice: str = "") -> dict[str, Any]:
        """Accept writes a session line. Reject leaves the transcript untouched."""
        episode_id = str(episode.get("id") or "").strip()
        if not episode_id:
            raise ValueError("У совета нет идентификатора")
        verb = (action or "").strip().lower()
        if verb not in {"accept", "reject"}:
            raise ValueError("Нужно принять или отклонить")
        if self.state(episode_id) in {"accepted", "rejected"}:
            decided = self._decisions[episode_id]
            return {
                "id": episode_id,
                "state": decided.get("state"),
                "written": False,
                "text": "",
            }
        if verb == "reject":
            self._decisions[episode_id] = {"state": "rejected", "choice": "", "at": time.time()}
            self._save()
            return {"id": episode_id, "state": "rejected", "written": False, "text": ""}
        text = acceptance_text(episode, choice)
        self._decisions[episode_id] = {
            "state": "accepted",
            "choice": (choice or "").strip(),
            "at": time.time(),
        }
        self._save()
        return {
            "id": episode_id,
            "state": "accepted",
            "written": True,
            "text": text,
            "conversation_id": str(episode.get("conversation_id") or ""),
            "session_id": str(episode.get("session_id") or ""),
        }
