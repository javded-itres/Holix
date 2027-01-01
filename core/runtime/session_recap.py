"""A one-line Recap of the session, for display only.

The line is not stored in the conversation. The UI prints ``Recap —`` and
the model returns only the sentence.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

_RECAP_SYSTEM = (
    "Write ONE sentence recap body for a user returning to this chat. "
    "Output ONLY the body. The UI adds the Recap label.\n\n"
    "LANGUAGE: write the body in the language of the user's messages. "
    "Keep file names and identifiers verbatim.\n\n"
    "Lead with agency:\n"
    '- «Вы спросили …» / "You asked …" when the session was questions '
    "or review and nothing was changed.\n"
    '- «Мы <глагол в прошедшем> …» / "We <past-tense verb> …" when '
    "the agent changed code, files, or settings.\n"
    "- If almost nothing happened: «Вы только начали этот разговор.» / "
    '"You had just begun this session."\n\n'
    "Shape: lead, then a colon, then the concrete files or behavior. "
    "About 25 to 40 words. One sentence.\n\n"
    "Never start with Recap. No bullets, markdown, or code fences. "
    "Do not invent work that is not in the transcript."
)

_LABELS = (
    "Recap —",
    "Recap—",
    "Recap -",
    "Recap:",
    "recap:",
    "Session recap:",
    "Summary:",
)


def clean_recap_text(raw: str) -> str:
    """One line, without a Recap label the model may have added."""
    out = " ".join((raw or "").split())
    for label in _LABELS:
        if out.startswith(label):
            out = out[len(label) :].strip()
            break
    if len(out) >= 2 and out[0] == out[-1] and out[0] in {'"', "'"}:
        out = out[1:-1].strip()
    if len(out) > 1200:
        out = out[:1200].rstrip() + "…"
    return out


def recap_transcript(messages: list[dict[str, Any]]) -> str:
    """Recent user and assistant text. Tool rows are left out."""
    blocks: list[str] = []
    used = 0
    for message in reversed(messages or []):
        role = str(message.get("role") or "")
        text = str(message.get("content") or "").strip()
        if role not in {"user", "assistant"} or not text:
            continue
        if text.startswith(("[Todo reminder]", "Continue the session goal")):
            continue
        if role == "user":
            piece = text[:400]
            block = f"User: {piece}"
        else:
            piece = text[-700:]
            block = f"Agent: {piece}"
        if used + len(block) > 3500 and blocks:
            break
        used += len(block)
        blocks.append(block)
    if not blocks:
        return ""
    blocks.reverse()
    users = sum(1 for block in blocks if block.startswith("User:"))
    agents = sum(1 for block in blocks if block.startswith("Agent:"))
    if users < 1 or agents < 1:
        return ""
    return "\n\n".join(blocks)


def _fingerprint(transcript: str) -> str:
    return hashlib.sha256(transcript.encode("utf-8")).hexdigest()[:16]


def _path(profile: str):
    try:
        from core.profile.names import profile_dir_for_name

        return profile_dir_for_name(profile) / "data" / "session_recaps.json"
    except Exception:
        return None


def cached_recap(profile: str, conversation_id: str, transcript: str = "") -> str:
    """Saved sentence. Empty when the transcript has changed."""
    path = _path(profile)
    if path is None or not path.is_file():
        return ""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    sessions = payload.get("sessions") if isinstance(payload, dict) else None
    row = sessions.get(conversation_id or "default") if isinstance(sessions, dict) else None
    if not isinstance(row, dict):
        return ""
    text = str(row.get("text") or "").strip()
    if transcript and str(row.get("fingerprint") or "") != _fingerprint(transcript):
        return ""
    return text


def store_recap(profile: str, conversation_id: str, text: str, transcript: str) -> None:
    path = _path(profile)
    if path is None:
        return
    payload: dict[str, Any] = {"sessions": {}}
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and isinstance(loaded.get("sessions"), dict):
                payload = loaded
        except (OSError, json.JSONDecodeError):
            payload = {"sessions": {}}
    payload.setdefault("sessions", {})
    payload["sessions"][conversation_id or "default"] = {
        "text": text.strip(),
        "fingerprint": _fingerprint(transcript),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


async def recap_for_messages(
    client: Any,
    model: str,
    messages: list[dict[str, Any]],
    *,
    profile: str,
    conversation_id: str,
) -> str:
    """Return the sentence. A matching cache skips the model."""
    transcript = recap_transcript(messages)
    if not transcript:
        return ""
    saved = cached_recap(profile, conversation_id, transcript)
    if saved:
        return saved
    from core.llm.side_model import complete_small

    try:
        raw = await complete_small(
            client,
            model,
            system=_RECAP_SYSTEM,
            user=transcript,
            max_tokens=120,
        )
    except Exception:
        return ""
    text = clean_recap_text(raw)
    if not text:
        return ""
    store_recap(profile, conversation_id, text, transcript)
    return text
