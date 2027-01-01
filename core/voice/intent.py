"""Choose chat or ReAct for one live-dialogue turn.

Ordinary talk stays a single reply. When the utterance, read with the
recent dialogue, asks for an action, the turn runs the ReAct loop.
"""

from __future__ import annotations

import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

_CLASSIFY = """Decide how a live voice assistant should handle the latest utterance.

chat — conversation only: greeting, opinion, explanation, or a question that needs no tools. Imperatives such as подумай, представь, расскажи, объясни, опиши stay chat.
react — the caller wants an action done: найди, запусти, сделай, создай, посмотри, and the same kind of order for files, commands, search, messages, calendar, or reminders. A short confirmation ("да", "yes") of an action the assistant just offered is also react.

Recent dialogue:
{history}

Latest utterance:
{utterance}

Reply with one word: chat or react."""

# Imperatives, not infinitives: «расскажи как найти» stays chat.
_REACT_COMMAND = re.compile(
    r"\b("
    r"найди|запусти|сделай|создай|посмотри|покажи|открой|"
    r"удали|отправь|выполни|выполняй|продолжай|продолжи|почини|исправь|запиши|напомни|"
    r"поставь|скачай|перемести|переименуй|проверь|прочитай|сохрани|"
    r"дорисуй|нарисуй|отрисуй|подключи|отключи|добавь|измени|поменяй|"
    r"собери|анимируй|переделай|доделай|"
    r"позвони|набери|сфотографируй|сфоткай|"
    r"find|start|run|make|create|look|show|open|delete|remove|"
    r"send|execute|fix|remind|schedule|check|read|save"
    r")\b",
    re.IGNORECASE,
)
_CHAT_COMMAND = re.compile(
    r"\b("
    r"подумай|представь|расскажи|объясни|опиши|придумай|сочини|"
    r"перескажи|обсуди|сравни|пофантазируй|вообрази|пошути|"
    r"think|imagine|tell|explain|describe|discuss|compare"
    r")\b",
    re.IGNORECASE,
)
# A task, not small talk: «нужно сделать графику», «надо создать файл».
_TASK = re.compile(
    r"\b(?:нужно|надо|необходимо|пора|хочу)\b(?:\W+\w+){0,6}\W+\b(?:"
    r"сделать|создать|запустить|найти|открыть|исправить|починить|"
    r"написать|нарисовать|собрать|реализовать|добавить|скачать|установить|"
    r"сгенерировать|поменять|изменить|записать|проверить|удалить|отправить|"
    r"сделал|создал|нарисовал|написал"
    r")\b",
    re.IGNORECASE,
)
# A correction of work already asked for, checked after chat verbs so
# «расскажи почему не выглядит» stays chat.
_CORRECTION = re.compile(
    r"(?:"
    r"не\s+выгляд\w*|не\s+похож\w*|"
    r"(?:опять\s+)?не\s+дела(?:ешь|ет|ете|л\b)|"
    r"ничего\s+не\s+дела|"
    r"долж\w*(?:\s+\S+){0,5}\s+(?!быть\b)\w+(?:ть|ти)\b"
    r")",
    re.IGNORECASE,
)
# «Приступай» after a request is an order to act, not a new chat topic.
_PROCEED = re.compile(
    r"^(?:приступай|приступи|начинай|начни|делай|займись|поехали|"
    r"выполняй|выполни|продолжай|продолжи|"
    r"вперёд|вперед|работай|go ahead|get started)(?:\b|[\s!.,]|$)",
    re.IGNORECASE,
)
# The caller names the mode. This pins it, unlike a one-turn action verb.
_MODE_REACT = re.compile(
    r"(?:"
    r"режим\w*\s+(?:действи\w*|react|реакта?)"
    r"|(?:переключ\w*|включи|перейди)\w*(?:\s+\S+){0,4}\s+(?:действи\w*|react|реакта?)"
    r")",
    re.IGNORECASE,
)
_MODE_CHAT = re.compile(
    r"(?:"
    r"режим\w*\s+(?:разговор\w*|чат\w*|chat)"
    r"|(?:переключ\w*|включи|перейди)\w*(?:\s+\S+){0,4}\s+(?:разговор\w*|чат\w*|chat)"
    r")",
    re.IGNORECASE,
)
_YES = re.compile(
    r"^(да|давай|ага|ок|окей|угу|сделай|подтверждаю|yes|yeah|do it|go ahead)\b",
    re.IGNORECASE,
)
_OFFER = re.compile(
    r"\b("
    r"сделать|создать|запустить|отправить|удалить|найти|исправить|"
    r"могу|хотите|shall i|want me to|should i"
    r")\b",
    re.IGNORECASE,
)


def parse_voice_mode(raw: str) -> str | None:
    """Return ``chat`` or ``react`` when the classifier reply is one of those words."""
    text = (raw or "").strip().lower()
    if not text:
        return None
    word = text.split()[0].strip(".,:;!?*\"'`")
    if word in {"react", "action", "tool", "tools"}:
        return "react"
    if word in {"chat", "talk", "dialogue", "dialog"}:
        return "chat"
    return None


def explicit_voice_mode(utterance: str) -> str | None:
    """Return a mode the caller asked to pin. Action wins over a chat mention."""
    text = (utterance or "").strip()
    if not text:
        return None
    if _MODE_REACT.search(text):
        return "react"
    if _MODE_CHAT.search(text):
        return "chat"
    return None


def command_voice_mode(utterance: str) -> str | None:
    """A known imperative decides the mode. An action verb wins over a chat verb."""
    text = (utterance or "").strip()
    if not text:
        return None
    if _REACT_COMMAND.search(text):
        return "react"
    if _CHAT_COMMAND.search(text):
        return "chat"
    if _TASK.search(text):
        return "react"
    if _CORRECTION.search(text):
        return "react"
    if _PROCEED.match(text):
        return "react"
    return None


def heuristic_voice_mode(utterance: str, history: list[dict[str, Any]]) -> str:
    """Fallback when the classifier does not answer. Default is chat."""
    command = command_voice_mode(utterance)
    if command:
        return command
    text = (utterance or "").strip()
    if _YES.search(text):
        for message in reversed(history):
            if str(message.get("role") or "") != "assistant":
                continue
            if _OFFER.search(str(message.get("content") or "")):
                return "react"
            break
    return "chat"


async def voice_execution_mode(agent: object, utterance: str, conversation_id: str) -> str:
    """``chat`` for talk, ``react`` when the dialogue is asking for an action."""
    command = command_voice_mode(utterance)
    if command:
        logger.info("voice mode %s for %r", command, (utterance or "")[:80])
        return command
    history = await _recent_dialogue(agent, conversation_id)
    try:
        decided = await _classify(agent, utterance, history)
    except Exception:
        logger.warning("Voice mode classifier failed", exc_info=True)
        decided = None
    mode = decided or heuristic_voice_mode(utterance, history)
    logger.info("voice mode %s for %r", mode, (utterance or "")[:80])
    return mode


async def _recent_dialogue(agent: object, conversation_id: str) -> list[dict[str, Any]]:
    memory = getattr(agent, "memory", None)
    getter = getattr(memory, "get_conversation", None)
    if getter is None or not conversation_id:
        return []
    try:
        rows = await getter(conversation_id, limit=6)
    except Exception:
        logger.debug("Could not load voice dialogue", exc_info=True)
        return []
    dialogue: list[dict[str, Any]] = []
    for row in rows or []:
        role = str(row.get("role") or "")
        if role not in {"user", "assistant"}:
            continue
        content = str(row.get("content") or "").strip()
        if content:
            dialogue.append({"role": role, "content": content[:240]})
    return dialogue[-4:]


async def _classify(agent: object, utterance: str, history: list[dict[str, Any]]) -> str | None:
    client = getattr(agent, "client", None)
    chat = getattr(getattr(client, "chat", None), "completions", None)
    create = getattr(chat, "create", None)
    if create is None:
        return None
    model = str(getattr(agent, "model", "") or "").strip()
    if not model:
        return None
    lines = [f"{item['role']}: {item['content']}" for item in history] or ["(none)"]
    messages = [
        {
            "role": "system",
            "content": "You route a live voice turn. Reply with only chat or react.",
        },
        {
            "role": "user",
            "content": _CLASSIFY.format(
                history="\n".join(lines),
                utterance=(utterance or "").strip()[:500],
            ),
        },
    ]
    import asyncio

    async with asyncio.timeout(8):
        response = await create(
            model=model,
            messages=messages,
            temperature=0,
            max_tokens=8,
        )
    content = ""
    choices = getattr(response, "choices", None) or []
    if choices:
        content = str(getattr(choices[0].message, "content", "") or "")
    return parse_voice_mode(content)
