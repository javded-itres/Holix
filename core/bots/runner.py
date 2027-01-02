"""Run a due bot as a headless agent turn and remember the result."""

from __future__ import annotations

import asyncio
import logging
import os
import sys
from datetime import UTC, datetime
from typing import Any

from core.bots.mail import post_message, recent_messages
from core.bots.store import BotStore, bot_agent, bot_folder

logger = logging.getLogger(__name__)

_active: set[tuple[str, str]] = set()
_tasks: dict[tuple[str, str], asyncio.Task[Any]] = {}


def build_bot_prompt(
    bot: dict[str, Any], teammates: list[str], messages: list[dict[str, Any]]
) -> str:
    """Standing orders plus the group notebook. This is the user turn, not a chat line."""
    lines = [
        f"You are the bot {bot.get('name')}.",
        "You run on this computer on a schedule. Do the standing orders now.",
        "If nothing changed, reply in one short sentence and stop.",
        "Do not ask the user a question. Nobody is waiting in this turn.",
        "Use the tools on this computer. If a service is not reachable, say so in the result.",
        "Do not invent a completed post, email, or calendar change.",
        "",
        f"Schedule: {bot.get('schedule') or ''}",
    ]
    folder = bot_folder(bot)
    if folder:
        lines.extend(
            [
                "",
                f"Working directory: {folder}",
                "Create and edit files only in this directory. "
                "Commands start here. Do not switch to another folder.",
            ]
        )
    chosen = bot_agent(bot)
    if chosen:
        lines.extend(["", f"Agent: {chosen}"])
    lines.extend(
        [
            "",
            "Standing orders:",
            str(bot.get("brief") or "").strip(),
        ]
    )
    group = str(bot.get("group") or "").strip()
    if group:
        others = ", ".join(teammates) if teammates else "none yet"
        lines.extend(
            [
                "",
                f"Group: {group}",
                f"Teammates: {others}",
                "Read their notes. If a note asks you for work that matches your orders, do it.",
                "To ask a teammate for a part of the task, call bot_say with a clear request.",
                "Do not wait for their reply in this run. Your own result is posted to the group.",
                "",
                "Recent group notes:",
            ]
        )
        if messages:
            for note in messages:
                lines.append(
                    f"- {note.get('at') or ''} {note.get('sender') or ''}: {note.get('text') or ''}"
                )
        else:
            lines.append("- none")
    return "\n".join(lines).strip()


async def _run_as_agent(
    agent: Any,
    prompt: str,
    chat_id: str,
    *,
    profile: str,
    agent_name: str,
) -> str:
    """One headless turn, with the chosen agent's prompt and tool bindings."""
    from core.tools import execution_context as ec
    from core.voice.hooks import _custom_agent

    custom = _custom_agent(profile, agent_name, agent) if agent_name else None
    persona_token = mcp_token = skill_token = None
    if custom is not None:
        persona = str(getattr(custom, "system_prompt", "") or "").strip()
        if persona:
            persona_token = ec.agent_persona_scope(persona)
        servers = list(getattr(custom, "mcp_servers", None) or [])
        if servers or not getattr(custom, "mcp_inherit", True):
            mcp_token = ec.mcp_assignments_scope({"main": servers})
        skills = list(getattr(custom, "skills", None) or [])
        if skills or not getattr(custom, "skills_inherit", True):
            skill_token = ec.skill_allowlist_scope(set(skills))
    try:
        return await agent.run(
            user_input=prompt,
            conversation_id=chat_id,
            execution_mode="react",
        )
    finally:
        if skill_token is not None:
            ec.reset_skill_allowlist_scope(skill_token)
        if mcp_token is not None:
            ec.reset_mcp_assignments_scope(mcp_token)
        if persona_token is not None:
            ec.reset_agent_persona_scope(persona_token)


def pin_bot_workspace(profile: str, conversation_id: str, folder: str) -> str:
    """Point this chat at the bot's folder. Tools and the shell start there."""
    path = (folder or "").strip()
    chat = (conversation_id or "").strip()
    if not path or not chat:
        return ""
    from core.sdd.change_workspace import bind_active_project

    bound = bind_active_project(
        profile,
        chat,
        path,
        project=".",
        locked=True,
        force=True,
        replace_worktree=True,
    )
    return str(path) if bound is not None else ""


def is_due(bot: dict[str, Any], now: datetime) -> bool:
    if str(bot.get("state") or "") != "running":
        return False
    if not str(bot.get("schedule") or "").strip():
        return False
    raw = str(bot.get("next_run_at") or "").strip()
    if not raw:
        return True
    try:
        when = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return True
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return when.astimezone(UTC) <= now


def profiles_with_bots() -> list[str]:
    from core.env_loader import holix_home

    root = holix_home() / "profiles"
    if not root.is_dir():
        return []
    found: list[str] = []
    try:
        entries = list(root.iterdir())
    except OSError:
        return []
    for entry in entries:
        if entry.is_dir() and (entry / "data" / "bots.json").is_file():
            found.append(entry.name)
    return found


def kick_bot(profile: str, bot_id: str) -> None:
    """Start one run if this process has a loop and the bot is not already in it."""
    key = (profile, bot_id)
    if key in _active or key in _tasks:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    task = loop.create_task(run_bot(profile, bot_id), name=f"bot-{profile}-{bot_id}")
    _tasks[key] = task

    def _forget(done: asyncio.Task[Any], key: tuple[str, str] = key) -> None:
        current = _tasks.get(key)
        if current is done:
            _tasks.pop(key, None)

    task.add_done_callback(_forget)


def stop_bot_task(profile: str, bot_id: str) -> None:
    task = _tasks.get((profile, bot_id))
    if task is not None and not task.done():
        task.cancel()


def dispatch_due_bots() -> None:
    """Called from the cron tick. Tests do not dispatch unless asked."""
    if "pytest" in sys.modules and os.environ.get("HOLIX_BOTS_DISPATCH") != "1":
        return
    now = datetime.now(UTC)
    for profile in profiles_with_bots():
        try:
            rows = BotStore(profile).list_bots()
        except Exception:
            logger.debug("bot list failed for %s", profile, exc_info=True)
            continue
        for bot in rows:
            bot_id = str(bot.get("id") or "")
            if not bot_id or (profile, bot_id) in _active:
                continue
            if is_due(bot, now):
                kick_bot(profile, bot_id)


async def run_bot(profile: str, bot_id: str, *, force: bool = False) -> str:
    """One standing-order turn. Returns ok, error, stopped, busy, or missing."""
    key = (profile, bot_id)
    if key in _active:
        return "busy"
    _active.add(key)
    store = BotStore(profile)
    container: Any = None
    loaded: dict[str, Any] | None = None
    outcome: dict[str, str] = {}
    started = False
    try:
        bot = store.get(bot_id)
        if bot is None:
            return "missing"
        if not force and bot.get("state") != "running":
            return "stopped"
        loaded = bot
        group = str(bot.get("group") or "")
        mates = [
            str(row.get("name") or "")
            for row in store.list_bots()
            if row.get("group") == group and row.get("id") != bot.get("id") and group
        ]
        notes = recent_messages(profile, group) if group else []
        prompt = build_bot_prompt(bot, [name for name in mates if name], notes)
        chat_id = f"bot-{bot_id}"
        folder = bot_folder(bot)
        if folder:
            pin_bot_workspace(profile, chat_id, folder)

        from core.bots.session import BotBusy, bot_chat_busy, play_bot_turn

        # A live user turn must finish. Bumping next_run here would skip it.
        if bot_chat_busy(profile, chat_id):
            return "busy"
        started = True
        bot["last_status"] = "running"
        store.save_row(bot)
        try:
            played = await play_bot_turn(
                profile,
                chat_id,
                prompt,
                shown="Запуск по расписанию",
                run_agent=bot_agent(bot),
            )
        except BotBusy:
            started = False
            return "busy"
        if played is not None:
            result = str(played or "").strip()
            outcome = {"last_status": "ok", "last_result": result[:4000], "last_error": ""}
            if group and result:
                from core.bots.chat import group_chat_id, publish_chat_line

                post_message(profile, group, str(bot.get("name") or bot_id), result[:800])
                publish_chat_line(
                    profile,
                    group_chat_id(group),
                    result[:800],
                    speaker=str(bot.get("name") or bot_id),
                )
            return "ok"

        from dataclasses import replace

        from core.di import create_agent, resolve_runtime_config
        from core.profile import ProfileManager

        config = ProfileManager().load_profile(profile)
        if folder:
            config.workspace_root = folder
        runtime = resolve_runtime_config(config)
        runtime = replace(runtime, product_hosts=False)
        agent, container = await create_agent(runtime)
        text = await _run_as_agent(
            agent,
            prompt,
            chat_id,
            profile=profile,
            agent_name=bot_agent(loaded),
        )
        result = str(text or "").strip()
        outcome = {"last_status": "ok", "last_result": result[:4000], "last_error": ""}
        if result:
            from core.bots.chat import announce_run

            announce_run(profile, bot, result)
        if group and result:
            post_message(profile, group, str(bot.get("name") or bot_id), result[:800])
        return "ok"
    except asyncio.CancelledError:
        outcome = {"last_status": "stopped", "last_error": ""}
        raise
    except Exception as exc:
        logger.exception("Bot %s/%s failed", profile, bot_id)
        message = str(exc)[:500]
        outcome = {"last_status": "error", "last_error": message}
        if loaded is not None and message:
            from core.bots.chat import announce_run

            announce_run(profile, loaded, message, error=True)
        return "error"
    finally:
        if container is not None:
            try:
                await container.close()
            except Exception:
                logger.debug("bot container close failed", exc_info=True)
        if started and loaded is not None:
            fresh = store.get(bot_id) or loaded
            if fresh.get("state") != "stopped":
                try:
                    from core.cron.expressions import format_next_run_iso

                    fresh["next_run_at"] = format_next_run_iso(str(fresh.get("schedule") or ""))
                except ValueError:
                    fresh["next_run_at"] = ""
            else:
                fresh["next_run_at"] = ""
            fresh["last_run_at"] = datetime.now(UTC).replace(microsecond=0).isoformat()
            fresh["run_count"] = int(fresh.get("run_count") or 0) + 1
            fresh.update(outcome)
            try:
                store.save_row(fresh)
            except Exception:
                logger.debug("bot result save failed", exc_info=True)
        _active.discard(key)
