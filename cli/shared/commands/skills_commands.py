"""Shared /skills command for TUI, Telegram, and CLI chat."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from core.skills.assignments import agents_for_skill
from core.skills.manager import SkillsManager


def _agent_slot(host: Any) -> str:
    return (
        getattr(host, "agent_slot", None)
        or getattr(getattr(host, "agent", None), "agent_slot", None)
        or "main"
    )


def _load_skills(host: Any) -> tuple[SkillsManager, str, Any]:
    config = getattr(host, "config", None)
    if config is None:
        from cli.core import init_profile

        profile = getattr(host, "profile", "default")
        config = init_profile(profile)

    from core.di import resolve_runtime_config

    runtime = resolve_runtime_config(config)
    mgr = SkillsManager(runtime)
    if getattr(host, "agent", None) and hasattr(host.agent, "skills"):
        mgr = host.agent.skills
        if not mgr.all_skills:
            mgr.load_all_skills()
    else:
        mgr.load_all_skills()

    return mgr, _agent_slot(host), config


def _skill_token_mark(skill: dict[str, Any]) -> str:
    from core.runtime.prompt_budget import SKILL_TOKEN_WARN, estimate_tokens

    tokens = estimate_tokens(str(skill.get("content") or ""))
    mark = " · over skill_view size" if tokens > SKILL_TOKEN_WARN else ""
    return f"~{tokens} tok{mark}"


def format_skills_message(
    host: Any,
    *,
    agent_slot: str | None = None,
    limit: int = 40,
    html: bool = False,
) -> str:
    mgr, default_slot, config = _load_skills(host)
    slot = agent_slot or default_slot
    skills_dir = Path(getattr(config, "skills_dir", "") or mgr.skills_dir)

    all_names = sorted(mgr.all_skills.keys())
    allowed_names = sorted(mgr.list_skill_names_for_agent(slot))
    assigns = getattr(config, "skill_assignments", None) or {}

    if html:
        from integrations.telegram.markdown import escape_html

        lines = [
            "<b>Skills</b>",
            f"dir: <code>{escape_html(str(skills_dir))}</code>",
            f"loaded: {len(all_names)} · agent <code>{escape_html(slot)}</code>: {len(allowed_names)}",
            "",
        ]
        if not all_names:
            lines.append("<i>No skills on disk. Use /hub or <code>holix hub install</code>.</i>")
            return "\n".join(lines)

        for name in allowed_names[:limit]:
            skill = mgr.all_skills.get(name, {})
            desc = escape_html((skill.get("description") or "")[:72])
            src = skill.get("_source", "")
            tag = f" [{src}]" if src else ""
            cost = escape_html(_skill_token_mark(skill))
            lines.append(f"• <code>{escape_html(name)}</code>{tag} <i>{cost}</i>")
            if desc:
                lines.append(f"  <i>{desc}</i>")

        if len(allowed_names) > limit:
            lines.append(f"<i>… +{len(allowed_names) - limit} more</i>")

        if slot != "main" and assigns.get(slot):
            lines.append("")
            lines.append(
                f"<i>Profile allowlist for '{escape_html(slot)}': "
                f"{len(assigns[slot])} skill(s). "
                f"<code>holix skills assign</code> to change.</i>"
            )
        elif slot == "main":
            lines.append("")
            lines.append(
                "<i>Main agent uses all profile skills. "
                "Sub-agents: <code>holix skills assign</code>.</i>"
            )

        return "\n".join(lines)

    lines = [
        f"[bold]Skills[/bold] · dir {skills_dir}",
        f"loaded {len(all_names)} · agent [cyan]{slot}[/cyan]: {len(allowed_names)} available",
        "",
    ]
    if not all_names:
        lines.append("[dim]No skills found. Try /hub or `holix hub install`.[/dim]")
        return "\n".join(lines)

    for name in allowed_names[:limit]:
        skill = mgr.all_skills.get(name, {})
        desc = (skill.get("description") or "")[:72]
        src = skill.get("_source", "")
        src_s = f" [{src}]" if src else ""
        assigned = ", ".join(agents_for_skill(assigns, name))
        extra = f" → {assigned}" if assigned else ""
        lines.append(f"  [cyan]{name}[/cyan]{src_s}{extra} [dim]{_skill_token_mark(skill)}[/dim]")
        if desc:
            lines.append(f"    [dim]{desc}[/dim]")

    if len(allowed_names) > limit:
        lines.append(f"  [dim]… +{len(allowed_names) - limit} more[/dim]")

    if slot != "main" and assigns.get(slot):
        lines.append(
            f"[dim]Allowlist for '{slot}': {len(assigns[slot])} skill(s). "
            f"`holix skills assign` to change.[/dim]"
        )
    elif slot == "main":
        lines.append(
            "[dim]Main agent: all profile skills. Sub-agents: `holix skills assign`.[/dim]"
        )

    return "\n".join(lines)


async def _send_telegram_skills_html(host: Any, html: str) -> None:
    """Deliver skills HTML to Telegram, splitting when over message size limit."""
    if hasattr(host, "_send_html_split"):
        await host._send_html_split(html)
        return
    if hasattr(host, "_send_html"):
        from integrations.telegram.markdown import split_telegram_html

        chunks = split_telegram_html(html)
        for chunk in chunks:
            await host._send_html(chunk)
        return
    host.transcript_write(html)


async def invoke_skill_by_name(host: Any, skill_name: str, args: str = "") -> bool:
    """Run a user-invocable skill by name. Returns True if the skill was found and started."""
    from pathlib import Path

    from core.hub.normalize import discover_skill_files, parse_skill_file
    from core.hub.slash_registry import load_skill_slash_commands
    from core.i18n import host_locale, t

    config = getattr(host, "config", None)
    if not config or not getattr(config, "skills_dir", None):
        return False

    skill_name = skill_name.strip()
    if not skill_name:
        return False

    agent_slot = _agent_slot(host)
    assignments = getattr(config, "skill_assignments", None) or {}
    skills_dir = Path(config.skills_dir)

    registered = {
        c.lstrip("/").lower()
        for c, _ in load_skill_slash_commands(
            skills_dir,
            agent_slot=agent_slot,
            skill_assignments=assignments,
        )
    }
    if skill_name.lower() not in registered:
        flat = skills_dir / f"{skill_name}.md"
        if not flat.exists():
            return False

    skill = None
    flat = skills_dir / f"{skill_name}.md"
    if flat.exists():
        skill = parse_skill_file(flat)
    if not skill:
        for sf in discover_skill_files(skills_dir):
            parsed = parse_skill_file(sf)
            if parsed and parsed.get("name") == skill_name:
                skill = parsed
                break
    if not skill:
        return False

    from core.skills.assignments import is_skill_allowed_for_agent

    lang = host_locale(host)
    if not is_skill_allowed_for_agent(skill, agent_slot, assignments):
        host.transcript_write(
            f"[yellow]{t('skill_not_assigned', lang, name=skill_name, slot=agent_slot)}[/yellow]"
        )
        return True

    body = skill.get("content", "")
    prompt = f"## Skill: {skill_name}\n\n{body}\n\n"
    if args.strip():
        prompt += f"## User request\n{args.strip()}"
    else:
        prompt += "## User request\nApply this skill to the current task."

    host.transcript_write(f"[dim]▸ skill /skill {skill_name}[/dim]")
    await host._send_message(prompt)
    return True


async def run_skill_invoke_command(host: Any, command: str) -> None:
    """Run `/skill <name> [args]` with optional autocomplete elsewhere in the UI."""
    from cli.shared.slash_input import normalize_slash_input

    normalized = normalize_slash_input(command).strip()
    lower = normalized.lower()
    if not (lower == "/skill" or lower.startswith("/skill ")):
        return

    rest = normalized[6:].strip() if len(normalized) > 6 else ""
    if not rest:
        host.transcript_write(
            "[dim]Usage: /skill <name> [args] — type /skill and pick from the list[/dim]"
        )
        return

    parts = rest.split(maxsplit=1)
    skill_name = parts[0]
    args = parts[1] if len(parts) > 1 else ""

    if not await invoke_skill_by_name(host, skill_name, args):
        from core.i18n import host_locale, t

        lang = host_locale(host)
        host.transcript_write(
            f"[yellow]{t('unknown_cmd', lang, cmd=f'/skill {skill_name}')}[/yellow]"
        )
        host.transcript_write(
            "[dim]Use /skills to list available skills, or /hub to install more.[/dim]"
        )


async def run_learn_command(host: Any, command: str = "/learn") -> None:
    """Author a skill from a source via a normal agent turn (or stage a path/text)."""
    from core.skills.learn import learn_turn_prompt, stage_learn_proposal

    from cli.shared.slash_input import normalize_slash_input

    normalized = normalize_slash_input(command).strip()
    rest = normalized[6:].strip() if len(normalized) > 6 else ""
    if not rest:
        host.transcript_write(
            "[dim]Usage: /learn <what to capture>\n"
            "Examples:\n"
            "  /learn how we just deployed staging\n"
            "  /learn https://docs.example.com/api\n"
            "  /learn ./docs/runbook.md[/dim]"
        )
        return

    looks_like_url = rest.startswith(("http://", "https://"))
    if looks_like_url and hasattr(host, "config"):
        try:
            rec = stage_learn_proposal(
                getattr(host.config, "skills_dir", ""),
                hint=rest,
                url=rest,
            )
            host.transcript_write(
                f"[green]Staged learn draft {rec.get('id')} ({rec.get('name')}). "
                "Approve in Settings → Skills or `holix skills approve`.[/green]"
            )
            return
        except Exception as exc:
            host.transcript_write(
                f"[yellow]Could not stage from source ({exc}). Asking the agent…[/yellow]"
            )

    if not hasattr(host, "_send_message"):
        host.transcript_write("[yellow]/learn needs an active chat session.[/yellow]")
        return
    host.transcript_write(f"[dim]▸ /learn {rest[:80]}[/dim]")
    await host._send_message(learn_turn_prompt(rest))


async def run_skills_command(host: Any, command: str = "/skills") -> None:
    """Show loaded skills for the current profile and agent slot."""
    parts = command.strip().split(maxsplit=1)
    slot_arg = parts[1].strip() if len(parts) > 1 else None
    if slot_arg and slot_arg.lower() == "pending":
        from core.skills.proposal import SkillProposalStore

        config = getattr(host, "config", None)
        skills_dir = getattr(config, "skills_dir", None) if config else None
        if not skills_dir:
            host.transcript_write("[yellow]No skills directory on this host.[/yellow]")
            return
        store = SkillProposalStore(skills_dir)
        store.expire_stale()
        rows = store.list_pending()
        if not rows:
            host.transcript_write("[dim]No pending skill proposals.[/dim]")
            return
        lines = ["[bold]Pending skill proposals[/bold]", ""]
        for rec in rows:
            lines.append(
                f"  [cyan]{rec.get('id')}[/cyan] {rec.get('action')} "
                f"[bold]{rec.get('name')}[/bold] — {(rec.get('description') or '')[:60]}"
            )
        lines.append("[dim]Approve: holix skills approve <id>[/dim]")
        host.transcript_write("\n".join(lines))
        return
    if slot_arg and slot_arg.lower() in {"quality", "score", "achievements"}:
        from core.skills.proposal import SkillProposalStore
        from core.skills.quality import score_tier

        config = getattr(host, "config", None)
        skills_dir = getattr(config, "skills_dir", None) if config else None
        if not skills_dir:
            host.transcript_write("[yellow]No skills directory.[/yellow]")
            return
        store = SkillProposalStore(skills_dir)
        store.expire_stale()
        rows = store.list_pending()
        lines = ["[bold]Skill quality[/bold]", ""]
        if not rows:
            lines.append("[dim]No pending drafts.[/dim]")
        for rec in rows:
            score = int(rec.get("quality_score") or 0)
            tier = rec.get("tier") or score_tier(score)
            label = tier.get("label_en") if isinstance(tier, dict) else ""
            auto = " auto" if rec.get("auto_applied") else ""
            lines.append(f"  {score:>3}/100 [{label}] {rec.get('name')} ({rec.get('id')}){auto}")
        lines.append("[dim]/learn or session drafts. Approve: holix skills approve <id>[/dim]")
        host.transcript_write("\n".join(lines))
        return
    if slot_arg and slot_arg.lower() == "curator":
        from core.skills.curator import SkillCurator

        mgr, _slot, config = _load_skills(host)
        report = SkillCurator(mgr).status()
        lines = [
            "[bold]Skill curator[/bold] (preview only)",
            f"curatable {report['curatable']}/{report['total']}",
            f"would stale: {', '.join(report['would_stale']) or '—'}",
            f"would archive: {', '.join(report['would_archive']) or '—'}",
            "[dim]Apply: holix skills prune --apply[/dim]",
        ]
        host.transcript_write("\n".join(lines))
        return

    if hasattr(host, "_interactive") and not slot_arg:
        await host._interactive.show_skills_picker()
        return

    if hasattr(host, "_send_html"):
        html = format_skills_message(
            host,
            agent_slot=slot_arg,
            html=True,
            limit=20,
        )
        await _send_telegram_skills_html(host, html)
        return

    text = format_skills_message(host, agent_slot=slot_arg, html=False)
    if hasattr(host, "_send_split_plain"):
        await host._send_split_plain(text)
    else:
        host.transcript_write(text)
