"""How much of the prompt the soul and skills already occupy.

Claude Code warns when MEMORY.md exceeds 200 lines or 25KB. Holix applies
the same ceiling to SOUL.md and reports each skill file the model can load
with skill_view.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

SOUL_LINE_LIMIT = 200
SOUL_BYTE_LIMIT = 25 * 1024
SKILL_TOKEN_WARN = 8_000


def estimate_tokens(text: str) -> int:
    raw = text or ""
    if not raw:
        return 0
    try:
        from core.context.token_counter import TokenCounter

        return TokenCounter().count_text_tokens(raw)
    except Exception:
        return max(1, len(raw) // 4)


def soul_budget(text: str, *, nbytes: int | None = None) -> dict[str, Any]:
    raw = text or ""
    lines = raw.count("\n") + (1 if raw and not raw.endswith("\n") else 0)
    size = len(raw.encode("utf-8")) if nbytes is None else nbytes
    over = lines > SOUL_LINE_LIMIT or size > SOUL_BYTE_LIMIT
    return {
        "lines": lines,
        "bytes": size,
        "tokens": estimate_tokens(raw),
        "over": over,
    }


def soul_warning(profile: str | None) -> str:
    try:
        from core.profile.soul import soul_path
    except Exception:
        return ""
    path = soul_path(profile)
    if not path.is_file():
        return ""
    try:
        blob = path.read_bytes()
    except OSError:
        return ""
    budget = soul_budget(blob.decode("utf-8", "replace"), nbytes=len(blob))
    if not budget["over"]:
        return ""
    return (
        f"SOUL.md is over the load budget ({budget['lines']} lines, {budget['bytes']} bytes; "
        f"limit {SOUL_LINE_LIMIT} lines or {SOUL_BYTE_LIMIT} bytes). Later text may be dropped."
    )


def _skill_rows(skills: Any | None, profile: str) -> list[tuple[str, int, bool]]:
    rows: list[tuple[str, int, bool]] = []
    seen: set[str] = set()
    catalog = getattr(skills, "all_skills", None) if skills is not None else None
    if isinstance(catalog, dict):
        for name, skill in catalog.items():
            if not isinstance(skill, dict):
                continue
            path = str(skill.get("filepath") or "")
            body = ""
            if path:
                try:
                    body = Path(path).read_text(encoding="utf-8")
                except OSError:
                    body = str(skill.get("content") or "")
            else:
                body = str(skill.get("content") or "")
            tokens = estimate_tokens(body)
            rows.append((str(name), tokens, tokens > SKILL_TOKEN_WARN))
            seen.add(str(name))
    if rows:
        return sorted(rows)
    try:
        from core.profile.names import profile_dir_for_name

        root = profile_dir_for_name(profile) / "data" / "skills"
    except Exception:
        return []
    if not root.is_dir():
        return []
    for path in sorted(root.rglob("*.md")):
        if path.name in seen:
            continue
        try:
            tokens = estimate_tokens(path.read_text(encoding="utf-8"))
        except OSError:
            continue
        rows.append((path.stem, tokens, tokens > SKILL_TOKEN_WARN))
    return rows


def format_prompt_budget(profile: str, skills: Any | None = None) -> str:
    """Plain-text report for /status."""
    lines = ["Prompt budget:"]
    warning = soul_warning(profile)
    if warning:
        lines.append(warning)
    else:
        try:
            from core.profile.soul import soul_path

            path = soul_path(profile)
            if path.is_file():
                blob = path.read_bytes()
                budget = soul_budget(blob.decode("utf-8", "replace"), nbytes=len(blob))
                lines.append(
                    f"SOUL.md: ~{budget['tokens']} tokens, {budget['lines']} lines, within the load limit"
                )
        except Exception:
            pass
    skill_rows = _skill_rows(skills, profile)
    if not skill_rows:
        lines.append("skills: none loaded")
        return "\n".join(lines)
    total = sum(tokens for _name, tokens, _over in skill_rows)
    lines.append(f"skills: {len(skill_rows)}, ~{total} tokens if every body is loaded")
    for name, tokens, over in skill_rows:
        mark = " — over the comfortable skill_view size" if over else ""
        lines.append(f"- {name}: ~{tokens} tokens{mark}")
    return "\n".join(lines)
