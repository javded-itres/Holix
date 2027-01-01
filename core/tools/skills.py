"""Agent tools for progressive skill loading and staged skill writes."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from core.hub.normalize import slugify_skill_name
from core.skills.proposal import SkillProposalStore, is_protected_skill
from core.tools.base import BaseTool
from core.tools.execution_context import get_conversation_id, get_profile_name
from core.tools.result import tool_err, tool_ok


def _skills_manager():
    from core.di import resolve_runtime_config
    from core.profile import ProfileManager
    from core.skills.manager import SkillsManager

    profile = (get_profile_name() or "").strip() or "default"
    manager = ProfileManager()
    if manager.profile_exists(profile):
        cfg = manager.load_profile(profile)
        mgr = SkillsManager(resolve_runtime_config(cfg))
    else:
        mgr = SkillsManager(resolve_runtime_config())
    if not mgr.all_skills:
        mgr.load_all_skills(defer_index=True)
    return mgr


def _read_support_file(skill: dict[str, Any], rel: str) -> str:
    raw = (rel or "").strip().lstrip("/")
    if not raw or ".." in Path(raw).parts:
        raise ValueError("invalid support file path")
    allowed_roots = ("references", "templates", "scripts", "examples", "assets")
    first = Path(raw).parts[0]
    if first not in allowed_roots:
        raise ValueError(f"path must be under {', '.join(allowed_roots)} (got {raw!r})")
    base = Path(str(skill.get("filepath") or ""))
    if base.name == "SKILL.md":
        root = base.parent
    else:
        root = base.parent / str(skill.get("name") or "")
        if not root.is_dir():
            raise FileNotFoundError(raw)
    target = (root / raw).resolve()
    if root.resolve() not in target.parents and target != root.resolve():
        raise ValueError("path escapes the skill directory")
    if not target.is_file():
        raise FileNotFoundError(raw)
    return target.read_text(encoding="utf-8", errors="replace")


def _skill_score(query: str, skill: dict[str, Any]) -> int:
    q = query.lower().strip()
    if not q:
        return 0
    name = str(skill.get("name") or "")
    desc = str(skill.get("description") or "")
    tags = " ".join(str(tag) for tag in (skill.get("tags") or []))
    blob = f"{name} {desc} {tags}".lower()
    score = 0
    if q == name.lower():
        score += 12
    if q in name.lower():
        score += 8
    if q in blob:
        score += 4
    for token in re.split(r"\s+", q):
        if len(token) < 2:
            continue
        if token in blob:
            score += 1
    return score


class SkillSearchTool(BaseTool):
    """Find skills by name, description, or tags. Does not load bodies."""

    def __init__(self) -> None:
        super().__init__()
        self.name = "skill_search"
        self.description = (
            "Search installed skills by name, description, or tags. "
            "The system prompt does not list them. "
            "Call this before skill_view. It returns short matches only, not SKILL.md."
        )
        self.risk_level = "no"
        self.parameters = {
            "type": "object",
            "additionalProperties": False,
            "required": ["query"],
            "properties": {
                "query": {"type": "string"},
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 20,
                    "default": 8,
                },
            },
        }

    async def execute(self, query: str = "", limit: int = 8, **_: Any) -> str:
        q = (query or "").strip()
        if not q:
            return tool_err("missing_query", "query is required")
        limit = max(1, min(int(limit or 8), 20))
        mgr = _skills_manager()
        from core.tools.execution_context import get_agent_slot

        slot = get_agent_slot() or "main"
        ranked: list[tuple[int, dict[str, Any]]] = []
        for skill in mgr.all_skills.values():
            if not mgr.is_allowed_for_agent(skill, slot):
                continue
            score = _skill_score(q, skill)
            if score <= 0:
                continue
            name = str(skill.get("name") or "")
            if not name:
                continue
            desc = " ".join(str(skill.get("description") or "").split())
            if len(desc) > 160:
                desc = desc[:157] + "..."
            tags = [str(tag) for tag in (skill.get("tags") or [])[:6]]
            ranked.append((score, {"name": name, "description": desc, "tags": tags}))
        ranked.sort(key=lambda pair: (-pair[0], pair[1]["name"]))
        matches = [item for _, item in ranked[:limit]]
        return tool_ok(matches=matches)


class SkillViewTool(BaseTool):
    """List skill index or load one skill (and optional support file)."""

    def __init__(self) -> None:
        super().__init__()
        self.name = "skill_view"
        self.description = (
            "Load one Holix skill by name (full SKILL.md). "
            "Find the name with skill_search first. "
            "Omit name only when the user asked for the full list. "
            "Optional path loads a support file under references/ templates/ "
            "scripts/ examples/ assets/."
        )
        self.risk_level = "no"
        self.parameters = {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Skill name. Empty = list index.",
                },
                "path": {
                    "type": "string",
                    "description": "Optional support file relative to the skill dir",
                },
            },
        }

    async def execute(self, name: str = "", path: str = "", **_: Any) -> str:
        mgr = _skills_manager()
        want = slugify_skill_name(name) if name else ""
        if not want:
            rows = []
            for skill_name, skill in sorted(mgr.all_skills.items()):
                desc = (skill.get("description") or "").strip()
                origin = skill.get("origin") or skill.get("_source") or ""
                rows.append(f"- {skill_name}: {desc}" + (f" [{origin}]" if origin else ""))
            if not rows:
                return "No skills installed."
            return "Skill index:\n" + "\n".join(rows)

        skill = mgr.all_skills.get(want)
        if not skill:
            return f"Skill {want!r} not found. Call skill_view() without name for the index."
        if path:
            try:
                return _read_support_file(skill, path)
            except (OSError, ValueError) as exc:
                return f"Could not read {path}: {exc}"
        mgr.mark_skill_used(want, conversation_id=get_conversation_id())
        desc = skill.get("description") or ""
        tags = ", ".join(skill.get("tags") or [])
        body = (skill.get("content") or "").strip()
        header = [f"# {want}", f"Description: {desc}"]
        if tags:
            header.append(f"Tags: {tags}")
        refused = int(skill.get("inline_shell_refused") or 0)
        if refused:
            header.append(f"Inline shell removed: {refused} command(s) were not run.")
        return "\n".join(header) + "\n\n" + body


class SkillManageTool(BaseTool):
    """Create or patch a skill by staging a pending proposal."""

    def __init__(self) -> None:
        super().__init__()
        self.name = "skill_manage"
        self.description = (
            "Create or patch a reusable skill. When the user asks to add, "
            "save, or install a skill, set live=true: it is written immediately "
            "into this agent's profile and assigned to main. Without live, the "
            "write is only a draft for later approval. Prefer patch over create "
            "when a similar skill exists. Use skill_view first."
        )
        self.risk_level = "low"
        self.parameters = {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["create", "patch"],
                    "description": "create a new draft or patch an existing skill",
                },
                "name": {
                    "type": "string",
                    "description": "Skill slug (existing name for patch)",
                },
                "content": {
                    "type": "string",
                    "description": "Full SKILL.md body (When to Use / Procedure / Pitfalls / Verification)",
                },
                "description": {
                    "type": "string",
                    "description": "One-line description (≤ 80 chars)",
                },
                "tags": {
                    "type": "string",
                    "description": "Comma-separated tags",
                },
                "old_string": {
                    "type": "string",
                    "description": "For patch: exact text to replace (preferred over full rewrite)",
                },
                "new_string": {
                    "type": "string",
                    "description": "For patch: replacement text",
                },
                "live": {
                    "type": "boolean",
                    "description": (
                        "True only when the user asked to add, save, or install "
                        "this skill. Writes it now. False stages a draft."
                    ),
                },
            },
            "required": ["action", "name"],
        }
        self._agent: Any = None

    def bind_agent(self, agent: Any) -> None:
        self._agent = agent

    async def execute(
        self,
        action: str = "create",
        name: str = "",
        content: str = "",
        description: str = "",
        tags: str = "",
        old_string: str = "",
        new_string: str = "",
        live: bool = False,
        **_: Any,
    ) -> str:
        action = (action or "create").strip().lower()
        if action not in {"create", "patch"}:
            return "action must be create or patch (delete is not available via this tool)."
        slug = slugify_skill_name(name)
        if not slug:
            return "name is required."
        mgr = _skills_manager()
        tag_list = [t.strip() for t in (tags or "").split(",") if t.strip()]
        existing = mgr.all_skills.get(slug)
        if is_protected_skill(existing, slug):
            return f"Refused: {slug!r} is a bundled/hub skill and cannot be overwritten."

        body = (content or "").strip()
        if action == "patch":
            if not existing:
                return f"No live skill named {slug!r} to patch. Use action=create or skill_view()."
            current = (existing.get("content") or "").strip()
            if old_string:
                if old_string not in current:
                    return "old_string not found in the current skill. Call skill_view first."
                body = current.replace(old_string, new_string or "", 1)
            elif not body:
                return "patch needs content or old_string/new_string."
            description = description or str(existing.get("description") or "")
            if not tag_list:
                tag_list = list(existing.get("tags") or [])

        if not body:
            return "content is required (When to Use / Procedure / Pitfalls / Verification)."

        if live:
            return self._write_live(
                mgr,
                action=action,
                slug=slug,
                body=body,
                description=description or slug,
                tags=tag_list,
                existing=existing,
            )

        store = SkillProposalStore(mgr.skills_dir)
        try:
            from core.skills.lifecycle import resolve_skill_locale, settle_proposal
            from core.skills.quality import heuristic_quality

            profile = get_profile_name() or "default"
            locale = resolve_skill_locale(profile)
            rec = store.stage(
                name=slug,
                action=action,
                content=body,
                description=description or slug,
                tags=tag_list,
                target_name=slug,
                origin="skill_manage",
                source_session=get_conversation_id(),
                reason="skill_manage",
                quality_score=heuristic_quality(
                    {
                        "action": action,
                        "description": description,
                        "content": body,
                    }
                ),
                locale=locale,
            )
            rec = settle_proposal(store, rec, manager=mgr, profile=profile, skill_data=rec)
        except ValueError as exc:
            return f"Could not stage skill: {exc}"
        score = rec.get("quality_score") or 0
        if rec.get("auto_applied"):
            return (
                f"Auto-approved {action} '{rec.get('name')}' (score {score}). Live skill written."
            )
        return (
            f"Staged {action} for '{rec.get('name')}' as {rec.get('id')} "
            f"(score {score}). Holix Desktop, Telegram, and MAX show approve and reject."
        )

    def _write_live(
        self,
        mgr: Any,
        *,
        action: str,
        slug: str,
        body: str,
        description: str,
        tags: list[str],
        existing: dict[str, Any] | None,
    ) -> str:
        try:
            if existing or action == "patch":
                mgr.patch_skill(
                    slug,
                    description=description,
                    content=body,
                    tags=tags,
                )
            else:
                mgr.save_skill(
                    slug,
                    description,
                    body,
                    tags=tags,
                    origin="user",
                    assign=True,
                )
        except (OSError, ValueError) as exc:
            return f"Could not save skill: {exc}"
        agent = self._agent
        skills = getattr(agent, "skills", None) if agent is not None else None
        if skills is not None and hasattr(skills, "load_all_skills"):
            try:
                skills.load_all_skills(defer_index=True)
            except Exception:
                pass
        verb = "Updated" if existing or action == "patch" else "Saved"
        return f"{verb} skill '{slug}' on this agent. It is available now."
