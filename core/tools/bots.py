"""Chat tools that create, control, and connect autonomous Desktop bots."""

from __future__ import annotations

from typing import Any

from core.tools.base import BaseTool


def bot_prompt_rule() -> str:
    """Always-on rule: a standing autonomous job is a bot, not a profile."""
    return (
        "When the user asks for an autonomous bot that keeps working on this computer "
        "(«создай бота», watch mail, watch the calendar, browse sites and report, "
        "generate images and post them, or any standing job), call `save_bot`. "
        "Pass start=true only when they asked to start it. "
        "A bot is not a Holix profile and not an Agents-tab sub-agent. "
        "Do not run `holix profile create`. "
        "Bots in the same group read each other's notes and can call `bot_say`. "
        "Each bot has a private chat with the user. "
        "Bots that share a group also share one group chat. "
        "Pass workspace when the bot should work in its own folder. "
        "An empty workspace keeps the profile folder. "
        "Pass agent with the name of an existing Agents-tab agent when the bot "
        "should run as that agent. An empty agent uses the main dialogue agent. "
        "To check work, call `control_bot` with action status or list. "
        "Start and stop with `control_bot` action start or stop. "
        "The Bots tab in Desktop lists them."
    )


def _profile(parent: Any) -> str:
    cfg = getattr(parent, "config", None)
    name = str(getattr(cfg, "profile_name", None) or "default")
    return name.strip() or "default"


def _public(row: dict[str, Any]) -> str:
    result = str(row.get("last_result") or "").strip().replace("\n", " ")
    if len(result) > 400:
        result = result[:400] + "…"
    error = str(row.get("last_error") or "").strip()
    return (
        f"{row.get('name')} state={row.get('state')} schedule={row.get('schedule')} "
        f"group={row.get('group') or '-'} agent={row.get('agent') or 'main'} "
        f"last={row.get('last_status') or '-'} "
        f"at={row.get('last_run_at') or '-'} runs={row.get('run_count') or 0}"
        + (f" error={error}" if error else "")
        + (f" result={result}" if result else "")
    )


class SaveBotTool(BaseTool):
    """Create or update one autonomous bot on this profile."""

    def __init__(self, parent_agent: Any):
        super().__init__()
        self._parent = parent_agent
        self.name = "save_bot"
        self.description = (
            "Create or update an autonomous bot that keeps doing a standing job on this "
            "computer. Use for «создай бота», mail watch, calendar watch, browsing sites, "
            "generating images and posting them, or any task that should repeat by itself. "
            "The bot appears in the Desktop Bots tab. It is not a Holix profile and not "
            "an Agents-tab sub-agent. Do not run holix profile create. "
            "Pass start=true only when the user asked to start it now."
        )
        self.risk_level = "medium"
        self.parameters = {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Short name, shown in the Bots tab. Example: mail-watch.",
                },
                "brief": {
                    "type": "string",
                    "description": (
                        "Standing orders: what to check and what to do, including when to "
                        "stay quiet. The bot follows this on every run."
                    ),
                },
                "schedule": {
                    "type": "string",
                    "description": (
                        "When it runs. Phrases like 'every 15 minutes', 'каждые 30 минут', "
                        "'каждый день в 9 утра', or a 5-field cron. Empty means every 15 minutes. "
                        "Pass 'off' to disable the regular run: the user calls that bot by name "
                        "in the group chat when there is work."
                    ),
                },
                "group": {
                    "type": "string",
                    "description": (
                        "Optional group name. Bots in the same group read each other's notes "
                        "and can ask each other for work. Empty means it works alone."
                    ),
                },
                "workspace": {
                    "type": "string",
                    "description": (
                        "Absolute working directory for this bot. Files and commands start "
                        "there. Empty keeps the profile folder. Omit to leave the saved folder."
                    ),
                },
                "agent": {
                    "type": "string",
                    "description": (
                        "Name of an existing agent from the Agents tab. The bot uses that "
                        "agent's instructions, skills, and tools. Empty means the main "
                        "dialogue agent. Omit to leave the saved agent."
                    ),
                },
                "start": {
                    "type": "boolean",
                    "description": "True only when the user asked to start the bot now.",
                },
            },
            "required": ["name", "brief"],
        }

    async def execute(
        self,
        name: str,
        brief: str = "",
        schedule: str = "",
        group: str = "",
        start: bool | None = None,
        workspace: str | None = None,
        agent: str | None = None,
    ) -> str:
        from core.bots.runner import kick_bot
        from core.bots.store import BotStore

        profile = _profile(self._parent)
        try:
            saved = BotStore(profile).upsert(
                name,
                brief,
                schedule=schedule,
                group=group,
                start=True if start else None,
                workspace=workspace,
                agent=agent,
            )
        except ValueError as exc:
            return f"Error: {exc}. A Holix profile was not created."
        manual = not str(saved.get("schedule") or "").strip()
        if saved.get("state") == "running" and not manual:
            kick_bot(profile, str(saved.get("id") or ""))
        started = saved.get("state") == "running" and not manual
        if manual:
            tail = "It has no regular schedule. Call it by name in the group chat."
        elif started:
            tail = "The first run has been started."
        else:
            tail = "It is stopped until the user starts it."
        return (
            f"Saved bot '{saved.get('name')}' on profile '{profile}'. "
            f"Schedule: {saved.get('schedule') or 'on call'}. Group: {saved.get('group') or 'none'}. "
            f"Folder: {saved.get('workspace') or 'profile'}. "
            f"Agent: {saved.get('agent') or 'main'}. "
            f"State: {saved.get('state')}. "
            "It is in the Desktop Bots tab. A Holix profile was not created. " + tail
        )


class ControlBotTool(BaseTool):
    """List, start, stop, or read the last result of a bot."""

    def __init__(self, parent_agent: Any):
        super().__init__()
        self._parent = parent_agent
        self.name = "control_bot"
        self.description = (
            "List, start, stop, or check autonomous bots on this profile. "
            "action=list shows every bot. action=status needs name and returns the last "
            "result. action=start and action=stop change the Bots tab switch. "
            "Use this when the user asks whether a bot is working or tells you to "
            "start or stop one."
        )
        self.risk_level = "medium"
        self.parameters = {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "description": "list, status, start, or stop.",
                },
                "name": {
                    "type": "string",
                    "description": "Bot name. Required for status, start, and stop.",
                },
            },
            "required": ["action"],
        }

    async def execute(self, action: str, name: str = "") -> str:
        from core.bots.runner import kick_bot, stop_bot_task
        from core.bots.store import BotStore

        profile = _profile(self._parent)
        store = BotStore(profile)
        op = (action or "").strip().lower()
        if op == "list":
            rows = store.list_bots()
            if not rows:
                return "No bots yet. The Desktop Bots tab is empty."
            return "\n".join(_public(row) for row in rows)
        if op not in {"status", "start", "stop"}:
            return "Error: action must be list, status, start, or stop."
        if not (name or "").strip():
            return "Error: name is required for that action."
        if op == "status":
            row = store.get(name)
            if row is None:
                return f"Error: no bot named '{name}'."
            text = _public(row)
            full = str(row.get("last_result") or "").strip()
            if full:
                text += "\n\nLast result:\n" + full[:1500]
            return text
        if op == "start":
            row = store.set_state(name, "running")
            if row is None:
                return f"Error: no bot named '{name}'."
            if row.get("state") != "running":
                return (
                    f"Bot '{row.get('name')}' has no regular schedule. "
                    "Call it by name in the group chat."
                )
            kick_bot(profile, str(row.get("id") or ""))
            return f"Bot '{row.get('name')}' is running. A run has been started."
        row = store.set_state(name, "stopped")
        if row is None:
            return f"Error: no bot named '{name}'."
        stop_bot_task(profile, str(row.get("id") or ""))
        return f"Bot '{row.get('name')}' is stopped."


class BotSayTool(BaseTool):
    """Leave a note for the other bots in this bot's group."""

    def __init__(self, parent_agent: Any):
        super().__init__()
        self._parent = parent_agent
        self.name = "bot_say"
        self.description = (
            "Post a note to a bot group. Other bots in that group read it on their next run. "
            "During a bot run, omit group to use this bot's group. "
            "From the user chat, pass the bot name or the group."
        )
        self.risk_level = "low"
        self.parameters = {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "The note for the group."},
                "name": {
                    "type": "string",
                    "description": "Bot whose group receives the note. Optional during that bot's own run.",
                },
                "group": {
                    "type": "string",
                    "description": "Group name. Optional when name or the current bot run already has one.",
                },
            },
            "required": ["text"],
        }

    async def execute(self, text: str, name: str = "", group: str = "") -> str:
        from core.bots.mail import post_message
        from core.bots.store import BotStore, slug_group

        profile = _profile(self._parent)
        body = (text or "").strip()
        if not body:
            return "Error: text is empty."
        store = BotStore(profile)
        label = slug_group(group)
        sender = (name or "").strip()
        if not label and sender:
            row = store.get(sender)
            if row is None:
                return f"Error: no bot named '{sender}'."
            label = str(row.get("group") or "")
            sender = str(row.get("name") or sender)
        if not label:
            cid = str(getattr(self._parent, "conversation_id", "") or "")
            if cid.startswith("bot-"):
                row = store.get(cid[4:])
                if row is not None:
                    label = str(row.get("group") or "")
                    sender = sender or str(row.get("name") or "")
        if not label:
            return "Error: this bot is not in a group. Set a group with save_bot first."
        note = post_message(profile, label, sender or "bot", body)
        if note is None:
            return "Error: the note was not saved."
        from core.bots.chat import group_chat_id, publish_chat_line

        who = sender or "bot"
        publish_chat_line(profile, group_chat_id(label), body, speaker=who)
        return f"Posted to group '{label}'. Teammates see it on their next run."


def register_bot_tools(registry: Any, parent_agent: Any) -> None:
    """Bots tab tools. Available even when background sub-agents are off."""
    registry.register(SaveBotTool(parent_agent))
    registry.register(ControlBotTool(parent_agent))
    registry.register(BotSayTool(parent_agent))
