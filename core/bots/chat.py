"""Private and group chats for Desktop bots.

A private chat uses the same conversation id as a scheduled run (``bot-<id>``).
A group chat is ``botgroup-<group>``. Lines are voice-room events, so Desktop
shows them. Agent memory alone never reaches the page.
"""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any

_BOT_PREFIX = "bot-"
_GROUP_PREFIX = "botgroup-"
_STORY_LIMIT = 200
_LOCKS: dict[str, threading.Lock] = {}
_GUARD = threading.Lock()


def bot_chat_id(bot_id: str) -> str:
    key = (bot_id or "").strip()
    return f"{_BOT_PREFIX}{key}" if key else ""


def group_chat_id(group: str) -> str:
    from core.bots.store import slug_group

    label = slug_group(group)
    return f"{_GROUP_PREFIX}{label}" if label else ""


def is_group_chat(conversation_id: str) -> bool:
    return (conversation_id or "").strip().startswith(_GROUP_PREFIX)


def is_bot_chat(conversation_id: str) -> bool:
    """A private bot chat. A group id does not start with ``bot-``."""
    cid = (conversation_id or "").strip()
    return cid.startswith(_BOT_PREFIX) and len(cid) > len(_BOT_PREFIX)


def bot_id_from_chat(conversation_id: str) -> str:
    if not is_bot_chat(conversation_id):
        return ""
    return conversation_id.strip()[len(_BOT_PREFIX) :]


def group_from_chat(conversation_id: str) -> str:
    if not is_group_chat(conversation_id):
        return ""
    return conversation_id.strip()[len(_GROUP_PREFIX) :]


def direct_prompt(profile: str, conversation_id: str, user_text: str) -> str | None:
    """Wrap a private-chat message with this bot's standing orders.

    Returns None when this is not a bot chat or the bot is gone, so a normal
    turn can still answer. A prompt that already addresses the bot is left alone.
    """
    if not is_bot_chat(conversation_id):
        return None
    user = (user_text or "").strip()
    if not user or user.startswith("You are the bot "):
        return None
    from core.bots.store import BotStore, bot_agent, bot_folder

    bot = BotStore(profile).get(bot_id_from_chat(conversation_id))
    if bot is None:
        return None
    group_line = ""
    if str(bot.get("group") or "").strip():
        group_line = " If a teammate should hear something on a later run, call bot_say."
    folder = bot_folder(bot)
    agent_line = ""
    chosen = bot_agent(bot)
    if chosen:
        agent_line = f"\nYou work as the agent {chosen}. Follow that agent's instructions."
    folder_line = ""
    if folder:
        folder_line = (
            f"\nWorking directory: {folder}\n"
            "Create and edit files only in this directory. "
            "Commands start here. Do not switch to another folder."
        )
    return (
        f"You are the bot {bot.get('name')}. "
        "The user is talking to you in your private chat.\n"
        f"Standing orders:\n{str(bot.get('brief') or '').strip()}"
        f"{agent_line}"
        f"{folder_line}\n"
        "Answer the user. Do the work they ask when it fits these orders."
        f"{group_line}\n"
        f"User: {user}"
    )


def _name_in_text(text: str, name: str) -> bool:
    token = (name or "").strip().lower()
    if not token:
        return False
    return re.search(rf"(?<![\w]){re.escape(token)}(?![\w])", text, flags=re.UNICODE) is not None


def mentioned_bots(text: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Bots whose name appears as a word in the message, including @name."""
    raw = (text or "").strip().lower()
    if not raw:
        return []
    found: list[dict[str, Any]] = []
    for row in rows:
        name = str(row.get("name") or row.get("id") or "").strip().lower()
        forms = {name, name.replace("-", " ")}
        if any(_name_in_text(raw, form) for form in forms if form):
            found.append(row)
    return found


def group_reply_prompts(
    profile: str,
    group: str,
    user_text: str,
    *,
    limit: int = 8,
) -> list[tuple[str, str, str, str]]:
    """One prompt per bot in the group, capped so one message cannot fan out forever.

    The third item is the group folder when one is set, otherwise that bot's
    own working directory, or empty for the profile folder.
    The fourth item is the Agents-tab agent, or empty for the main dialogue agent.
    """
    from core.bots.mail import recent_messages
    from core.bots.store import BotStore, bot_agent, bot_folder, slug_group

    label = slug_group(group)
    user = (user_text or "").strip()
    if not label or not user:
        return []
    store = BotStore(profile)
    shared, _phone = store.group_workspace_info(label)
    rows = [row for row in store.list_bots() if str(row.get("group") or "") == label]
    named = mentioned_bots(user, rows)
    if named:
        rows = named
    else:
        rows = [row for row in rows if str(row.get("schedule") or "").strip()]
    named_ids = {str(row.get("id") or "") for row in named}
    notes = recent_messages(profile, label)
    if notes:
        note_block = "\n".join(
            f"- {note.get('at') or ''} {note.get('sender') or ''}: {note.get('text') or ''}"
            for note in notes
        )
    else:
        note_block = "- none"
    prompts: list[tuple[str, str, str, str]] = []
    for row in rows[: max(0, limit)]:
        name = str(row.get("name") or row.get("id") or "bot")
        folder = shared or bot_folder(row)
        chosen = bot_agent(row)
        folder_line = ""
        if folder:
            folder_line = (
                f"\nWorking directory: {folder}\n"
                "Create and edit files only in this directory. "
                "Commands start here. Do not switch to another folder.\n"
            )
        prompt = (
            f"You are the bot {name} in the group chat {label}.\n"
            f"Standing orders:\n{str(row.get('brief') or '').strip()}\n"
            + (
                f"You work as the agent {chosen}. Follow that agent's instructions.\n"
                if chosen
                else ""
            )
            + f"{folder_line}\n"
            f"Recent group notes:\n{note_block}\n\n"
            + (
                "The user called you by name in the group chat. "
                "Do the work they asked. If they did not name a task, "
                "do your standing orders once. "
                "Speak only for yourself. "
                "You may call bot_say to leave a note for later runs.\n"
                if str(row.get("id") or "") in named_ids
                else "The user wrote in the group chat. "
                "If the message asks you to act, do the work. "
                "Otherwise answer in one or two sentences. "
                "Speak only for yourself. "
                "You may call bot_say to leave a note for later runs.\n"
            )
            + f"User: {user}"
        )
        prompts.append((name, prompt, folder, chosen))
    return prompts


def _lock(path: Path) -> threading.Lock:
    key = str(path)
    with _GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _LOCKS[key] = lock
        return lock


def story_file(profile: str, conversation_id: str) -> Path:
    """Existing room file for this chat, or the local user's file."""
    from core.profile.names import profile_dir_for_name
    from core.voice.rooms import _SAFE, story_path

    folder = profile_dir_for_name(profile) / "voice_rooms"
    safe = _SAFE.sub("_", (conversation_id or "").strip())[:80] or "voice"
    if folder.is_dir():
        try:
            children = sorted(folder.iterdir(), key=lambda item: item.name)
        except OSError:
            children = []
        for child in children:
            if not child.is_dir():
                continue
            candidate = child / f"{safe}.json"
            if candidate.is_file():
                return candidate
    return story_path(profile, "local", conversation_id)


def _live_session(profile: str, conversation_id: str) -> Any:
    from core.voice.rooms import rooms

    wanted_profile = (profile or "default").strip() or "default"
    wanted = (conversation_id or "").strip()
    for key, session in list(rooms._rooms.items()):
        if not key or key[0] != wanted_profile:
            continue
        if str(getattr(session, "conversation_id", "") or "") != wanted:
            continue
        if getattr(session, "closed", False):
            continue
        return session
    return None


def _append_story_file(path: Path, text: str, *, role: str, speaker: str = "") -> None:
    kind = role if role in {"transcript", "agent", "media", "ask"} else "agent"
    with _lock(path):
        rows: list[dict[str, Any]] = []
        if path.is_file():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                loaded = []
            if isinstance(loaded, list):
                rows = [row for row in loaded if isinstance(row, dict)]
        row: dict[str, Any] = {"type": kind, "text": text, "final": True, "state": "", "name": ""}
        who = (speaker or "").strip()
        if who:
            row["speaker"] = who
        rows.append(row)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(rows[-_STORY_LIMIT:], ensure_ascii=False),
            encoding="utf-8",
        )
        temporary.replace(path)


def publish_chat_line(
    profile: str,
    conversation_id: str,
    text: str,
    *,
    role: str = "agent",
    speaker: str = "",
) -> None:
    """Show one line in a bot chat. A live room is updated; otherwise the file is.

    ``speaker`` is the bot name in a group chat. The page draws that name and icon.
    """
    body = (text or "").strip()
    cid = (conversation_id or "").strip()
    who = (speaker or "").strip()
    if not body or not cid:
        return
    if len(body) > 4000:
        body = body[:4000]
    session = _live_session(profile, cid)
    if session is not None:
        from core.voice.live import VoiceEvent

        kind = role if role in {"transcript", "agent"} else "agent"
        session._emit_now(VoiceEvent(type=kind, text=body, final=True, speaker=who))
        return
    _append_story_file(story_file(profile, cid), body, role=role, speaker=who)


def announce_run(profile: str, bot: dict[str, Any], text: str, *, error: bool = False) -> None:
    """Put a scheduled result in the private chat, and a success in the group chat."""
    bot_id = str(bot.get("id") or "").strip()
    body = (text or "").strip()
    if not bot_id or not body:
        return
    name = str(bot.get("name") or bot_id)
    if error:
        body = f"Error: {body}"[:500]
    publish_chat_line(profile, bot_chat_id(bot_id), body)
    group = str(bot.get("group") or "").strip()
    if group and not error:
        publish_chat_line(profile, group_chat_id(group), body, speaker=name)
