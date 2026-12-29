"""A short look before an irreversible step. No fact, no tip, no wait."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from typing import Any

from core.attention.collect import open_book
from core.attention.deliver import deliver_episodes
from core.attention.store import acceptance_text

logger = logging.getLogger(__name__)

_facts: ContextVar[list[dict[str, Any]]] = ContextVar("holix_turn_facts", default=[])
_request: ContextVar[str] = ContextVar("holix_turn_request", default="")
_waiters: dict[str, asyncio.Future[tuple[str, str]]] = {}

_READ = frozenset(
    {
        "read_file",
        "list_directory",
        "grep",
        "glob",
        "web_search",
        "search_files",
        "session_search",
        "tool_search",
    }
)
_LONG_EDIT = 1200
_GENERIC = (
    "кажется",
    "вы заняты",
    "пора сделать",
    "you seem",
    "time to commit",
    "делать как просили",
    "do as asked",
)
_KEEP = frozenset({"today", "keep", "book"})
_SYSTEM = (
    "Разбери одно необратимое действие по уже данным фактам. "
    'Ответ — только JSON. Если факта для другой цены нет, верни {"proceed": true}. '
    'Иначе верни {"cost": "одна конкретная цена", "options": [{"id": "...", "label": "..."}]} '
    "не больше трёх вариантов. Не выдумывай факты и не давай общий совет без выбора."
)


def begin_turn(request: str) -> None:
    """Drop facts from the previous request."""
    _facts.set([])
    _request.set((request or "").strip())


def turn_facts(profile: str) -> list[dict[str, Any]]:
    name = (profile or "").strip()
    rows: list[dict[str, Any]] = []
    for item in _facts.get():
        if not isinstance(item, dict):
            continue
        owner = str(item.get("profile") or name)
        if owner == name:
            rows.append(item)
    return rows


def remember_tool_result(profile: str, tool_name: str, result: Any) -> None:
    """Keep a fact this turn already fetched. Another profile is ignored."""
    name = (profile or "").strip()
    if not name or not isinstance(result, str) or result.startswith("Error"):
        return
    parsed: Any = None
    stripped = result.strip()
    if stripped.startswith("{"):
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError:
            parsed = None
    if isinstance(parsed, dict) and ("calendar" in parsed or "request" in parsed):
        owner = str(parsed.get("profile") or name)
        if owner != name:
            return
        fact = dict(parsed)
        fact["profile"] = name
        _push(fact)
        return
    if tool_name not in _READ and tool_name != "fetch_url":
        return
    text = result.strip()
    if not text:
        return
    _push({"profile": name, "tool": tool_name, "text": text[:1200]})


def pauses_for_review(tool_name: str, arguments: dict[str, Any] | None) -> bool:
    """Booking, mailing, delete, and a long edit wait. Read and search do not."""
    name = (tool_name or "").strip().lower()
    args = arguments or {}
    if not name or name in _READ or name.startswith("read_") or "search" in name:
        return False
    if "notebook" in name:
        return False
    if name == "fetch_url":
        return str(args.get("method") or "GET").upper() not in {"", "GET", "HEAD"}
    if name == "delete_file":
        return True
    if name in {"write_file", "patch_file", "apply_patch"}:
        body = str(args.get("content") or args.get("patch") or args.get("new_string") or "")
        return len(body) >= _LONG_EDIT
    if name == "run_terminal_command":
        command = f" {str(args.get('command') or '').lower()} "
        return any(
            token in command for token in (" rm ", " unlink ", " sendmail ", " mailx ", " delete ")
        )
    return any(token in name for token in ("calendar", "book", "smtp", "mail"))


def calendar_preview(
    profile: str, request: str, facts: list[dict[str, Any]]
) -> dict[str, Any] | None:
    """Read a calendar snapshot this profile already has. Do not invent one."""
    name = (profile or "").strip()
    for fact in facts:
        if not isinstance(fact, dict) or str(fact.get("profile") or name) != name:
            continue
        calendar = fact.get("calendar")
        if not isinstance(calendar, dict):
            continue
        today = calendar.get("today") if isinstance(calendar.get("today"), dict) else {}
        requested = today.get("requested") if isinstance(today.get("requested"), dict) else {}
        block = (
            today.get("only_long_free_block")
            if isinstance(today.get("only_long_free_block"), dict)
            else {}
        )
        tomorrow = calendar.get("tomorrow") if isinstance(calendar.get("tomorrow"), dict) else {}
        if not requested or not block or not tomorrow.get("participants_free"):
            continue
        start = str(requested.get("start") or block.get("start") or "").strip()
        end = str(requested.get("end") or block.get("end") or "").strip()
        if not start or not end:
            continue
        if str(block.get("start") or "") != start or str(block.get("end") or "") != end:
            continue
        return {
            "cost": (
                f"Если занять сегодня {start}–{end}, на неделе не останется цельного блока на работу. "
                "Завтра в это время свободны все участники, и сегодняшний день можно оставить под работу."
            ),
            "options": [
                {"id": "move", "label": "Перенести на завтра"},
                {"id": "shorten", "label": "Сократить"},
                {"id": "today", "label": "Всё равно сегодня"},
            ],
            "request": str(fact.get("request") or request or "").strip(),
        }
    return None


def parse_preview(raw: str) -> dict[str, Any] | None:
    """Drop an empty or generic model reply so the turn continues."""
    text = (raw or "").strip()
    if not text:
        return None
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict) or payload.get("proceed") is True:
        return None
    cost = str(payload.get("cost") or "").strip()
    if len(cost) < 12 or any(phrase in cost.lower() for phrase in _GENERIC):
        return None
    options: list[dict[str, str]] = []
    raw_options = payload.get("options")
    if not isinstance(raw_options, list):
        return None
    for item in raw_options:
        if not isinstance(item, dict):
            continue
        label = str(item.get("label") or "").strip()
        if not label:
            continue
        choice = str(item.get("id") or label).strip()
        options.append({"id": choice, "label": label})
        if len(options) == 3:
            break
    if not options:
        return None
    return {"cost": cost, "options": options}


def release_preview(episode_id: str, action: str, choice: str = "") -> None:
    """Unblock the turn that is waiting on this tip."""
    waiter = _waiters.get(episode_id)
    if waiter is not None and not waiter.done():
        waiter.set_result(((action or "").strip().lower(), (choice or "").strip()))


async def consider_action(
    *,
    profile: str,
    conversation_id: str,
    tool_name: str,
    arguments: dict[str, Any] | None,
    execute: Callable[[], Awaitable[Any]],
    agent: Any | None = None,
    complete: Callable[[Any, str], Awaitable[str]] | None = None,
    settle: Callable[[dict[str, Any]], Awaitable[tuple[str, str]]] | None = None,
) -> Any:
    """Wait only when a concrete cost is visible. Otherwise run the action."""
    if not pauses_for_review(tool_name, arguments):
        return await execute()
    try:
        book = open_book(profile)
    except Exception:
        return await execute()
    if not book.enabled:
        return await execute()
    facts = turn_facts(profile)
    request = _request.get() or _request_from(facts, tool_name, arguments or {})
    review = calendar_preview(profile, request, facts)
    if review is None:
        from core.attention.desktop_facts import outside_edit_preview

        review = outside_edit_preview(profile, tool_name, arguments)
    if review is None and not facts:
        return await execute()
    if review is None:
        raw = ""
        try:
            runner = complete or _complete_with_agent
            raw = await runner(agent, _prompt(request, facts))
        except Exception:
            logger.debug("action preview failed", exc_info=True)
            raw = ""
        review = parse_preview(raw)
    if review is None:
        return await execute()
    episode_id = _episode_id(profile, conversation_id, tool_name, review.get("request") or request)
    if book.state(episode_id) == "rejected":
        return await execute()
    if book.state(episode_id) == "accepted":
        saved = book.episode_for(episode_id) or {}
        choice = str((book._decisions.get(episode_id) or {}).get("choice") or "")
        if choice in _KEEP:
            return await execute()
        return _replacement(saved, choice)
    episode = {
        "id": episode_id,
        "profile": profile,
        "session_id": conversation_id,
        "conversation_id": conversation_id,
        "kind": "preview",
        "text": str(review.get("cost") or ""),
        "options": list(review.get("options") or []),
        "state": "pending",
    }
    book.mark_shown([episode])
    try:
        await deliver_episodes(profile, [episode])
    except Exception:
        logger.debug("action preview delivery failed", exc_info=True)
    if settle is not None:
        action, choice = await settle(episode)
    else:
        action, choice = await _wait(episode_id)
    if action == "reject" or choice in _KEEP:
        return await execute()
    fresh = open_book(profile).episode_for(episode_id) or episode
    return _replacement(fresh, choice)


def _push(fact: dict[str, Any]) -> None:
    rows = list(_facts.get())
    rows.append(fact)
    _facts.set(rows[-8:])


def _request_from(facts: list[dict[str, Any]], tool_name: str, arguments: dict[str, Any]) -> str:
    for fact in facts:
        request = str(fact.get("request") or "").strip()
        if request:
            return request
    return f"{tool_name} {json.dumps(arguments, ensure_ascii=False)[:400]}"


def _prompt(request: str, facts: list[dict[str, Any]]) -> str:
    slim = []
    for fact in facts[:6]:
        item = {
            key: fact.get(key) for key in ("tool", "text", "request", "calendar") if key in fact
        }
        slim.append(item)
    return json.dumps({"request": request, "facts": slim}, ensure_ascii=False)[:4000]


def _episode_id(profile: str, conversation_id: str, tool_name: str, request: str) -> str:
    digest = hashlib.sha1(
        f"{profile}|{conversation_id}|{tool_name}|{request}".encode()
    ).hexdigest()[:12]
    return f"preview:{digest}"


def _replacement(episode: dict[str, Any], choice: str) -> str:
    text = acceptance_text(episode, choice)
    return f"{text}\nИсходное действие не выполнено. Сделай выбранный путь."


async def _wait(episode_id: str) -> tuple[str, str]:
    loop = asyncio.get_running_loop()
    waiter: asyncio.Future[tuple[str, str]] = loop.create_future()
    _waiters[episode_id] = waiter
    try:
        return await waiter
    finally:
        if _waiters.get(episode_id) is waiter:
            _waiters.pop(episode_id, None)


async def _complete_with_agent(agent: Any | None, user: str) -> str:
    if agent is None:
        return ""
    from core.llm.side_model import complete_small

    return await complete_small(
        getattr(agent, "client", None),
        str(getattr(agent, "model", "") or ""),
        system=_SYSTEM,
        user=user,
        max_tokens=220,
    )
