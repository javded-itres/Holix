"""Nightly memory draft: flag duplicates and contradictions, delete nothing."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.memory.review import analyze_memory_items, normalize_fact

logger = logging.getLogger(__name__)

INTERVAL_S = 24 * 60 * 60
_task: asyncio.Task[None] | None = None


def _memory_dir(profile: str | None) -> Path | None:
    try:
        from core.profile.names import profile_dir_for_name

        return profile_dir_for_name(profile) / "data" / "memory"
    except Exception:
        return None


def queue_path(profile: str | None) -> Path | None:
    root = _memory_dir(profile)
    if root is None:
        return None
    return root / "review_queue.json"


def _stamp_path(profile: str | None) -> Path | None:
    root = _memory_dir(profile)
    if root is None:
        return None
    return root / "consolidate_at"


def build_review_draft(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rows the nightly pass would ask about. Nothing is deleted."""
    draft: list[dict[str, Any]] = []
    for item in analyze_memory_items(items):
        suggestion = str(item.get("suggestion") or "")
        if suggestion not in {"forget", "revise"}:
            continue
        draft.append(
            {
                "kind": str(item.get("kind") or "semantic"),
                "key": str(item.get("key") or ""),
                "content": str(item.get("content") or ""),
                "suggestion": suggestion,
                "reason": str(item.get("reason") or ""),
                "updated_at": str(item.get("updated_at") or ""),
                "conversation_id": str(item.get("conversation_id") or ""),
                "message_ref": str(item.get("message_ref") or ""),
            }
        )
    return draft


def write_review_queue(profile: str | None, items: list[dict[str, Any]]) -> None:
    path = queue_path(profile)
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "built_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "items": items,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_review_queue(profile: str | None) -> list[dict[str, Any]]:
    path = queue_path(profile)
    if path is None or not path.is_file():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    items = payload.get("items") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict)]


def apply_nightly_draft(
    items: list[dict[str, Any]],
    draft: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Use the nightly suggestion when the stored text is still the same."""
    by_key = {
        (str(row.get("kind") or ""), str(row.get("key") or "")): row
        for row in draft
        if str(row.get("key") or "").strip()
    }
    for item in items:
        queued = by_key.get((str(item.get("kind") or ""), str(item.get("key") or "")))
        if queued is None:
            continue
        if normalize_fact(str(item.get("content") or "")) != normalize_fact(
            str(queued.get("content") or "")
        ):
            continue
        suggestion = str(queued.get("suggestion") or "")
        if suggestion not in {"forget", "revise"}:
            continue
        item["suggestion"] = suggestion
        item["reason"] = str(queued.get("reason") or item.get("reason") or "")
        item["from_nightly"] = True
    return items


def nightly_note(profile: str | None) -> str:
    count = len(load_review_queue(profile))
    if count <= 0:
        return ""
    return (
        f"Nightly memory review is waiting: {count} rows. Call review_memory. Nothing was deleted."
    )


def stamp_due(profile: str | None, *, now: float | None = None) -> bool:
    path = _stamp_path(profile)
    if path is None or not path.is_file():
        return True
    try:
        seen = float(path.read_text(encoding="utf-8").strip() or "0")
    except (OSError, ValueError):
        return True
    return (now if now is not None else time.time()) - seen >= INTERVAL_S


def _touch_stamp(profile: str | None) -> None:
    path = _stamp_path(profile)
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(str(int(time.time())), encoding="utf-8")


async def load_keyed_facts(profile: str) -> list[dict[str, Any]]:
    """Semantic and strategic rows for one profile. Conversations stay out of the draft."""
    from core.di import resolve_runtime_config
    from core.memory.facade import MemoryFacade
    from core.profile import ProfileManager

    manager = ProfileManager()
    if not manager.profile_exists(profile):
        return []
    facade = MemoryFacade(resolve_runtime_config(manager.load_profile(profile)))
    await facade.initialize_db()
    items: list[dict[str, Any]] = []
    try:
        for row in await facade.semantic.get_all_facts():
            items.append({**row, "kind": "semantic"})
        for row in await facade.strategic.get_all_strategies():
            items.append({**row, "kind": "strategic"})
    except RuntimeError:
        return items
    return items


async def consolidate_profile(profile: str) -> dict[str, Any]:
    """Write the review draft and the day stamp. Does not delete rows."""
    facts = await load_keyed_facts(profile)
    draft = build_review_draft(facts)
    write_review_queue(profile, draft)
    _touch_stamp(profile)
    return {"profile": profile, "scanned": len(facts), "flagged": len(draft)}


async def consolidate_due_profiles() -> None:
    from core.profile import ProfileManager

    try:
        names = ProfileManager().list_profiles()
    except Exception:
        logger.debug("memory consolidate could not list profiles", exc_info=True)
        return
    for profile in names:
        if not stamp_due(profile):
            continue
        try:
            result = await consolidate_profile(profile)
            logger.info(
                "memory consolidate %s scanned=%s flagged=%s",
                profile,
                result["scanned"],
                result["flagged"],
            )
        except Exception:
            logger.warning("memory consolidate failed for %s", profile, exc_info=True)
            _touch_stamp(profile)


def schedule_memory_consolidate() -> None:
    """Start one consolidate pass if the cron tick is inside a running loop."""
    global _task
    if _task is not None and not _task.done():
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    _task = loop.create_task(consolidate_due_profiles(), name="holix-memory-consolidate")
