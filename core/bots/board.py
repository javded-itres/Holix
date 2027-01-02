"""What the virtual office board shows for one bot group.

Each member keeps a private todo list. The group's shared folder can hold an
SDD change: its checklist is the common work, and ``request.md`` is the
person's main request. When the group has no folder of its own, bots that
all work in one directory use that directory. A session goal on the group
chat wins over the request file.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from core.bots.store import BotStore, slug_group
from core.runtime.todo_list import get_todos, items_as_dicts


def _plain(path: Path, limit: int = 500) -> str:
    if not path.is_file():
        return ""
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""
    lines: list[str] = []
    for line in raw.splitlines():
        text = line.strip()
        if not text or text.startswith("#") or text.startswith("<!--"):
            continue
        lines.append(text)
    return " ".join(lines).strip()[:limit]


def _sdd_board(workspace: Path) -> tuple[list[dict[str, Any]], dict[str, str]]:
    from core.sdd.paths import change_dir, changes_root
    from core.sdd.store import SpecStore
    from core.sdd.tasks import parse_tasks_markdown

    empty = {"text": "", "status": ""}
    root = Path(workspace)
    try:
        store = SpecStore(root)
        if not store.is_initialized():
            return [], empty
        changes = store.list_changes()
    except (OSError, ValueError):
        return [], empty
    if not changes:
        return [], empty
    folder = changes_root(root)
    rows: list[dict[str, Any]] = []
    for change in changes:
        cid = str(change.get("change_id") or "")
        if not cid:
            continue
        path = change_dir(root, cid) / "tasks.md"
        tasks: list[dict[str, Any]] = []
        if path.is_file():
            try:
                parsed = parse_tasks_markdown(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError):
                parsed = []
            for task in parsed:
                title = str(task.text or "").strip()
                if not title:
                    continue
                tasks.append(
                    {
                        "id": str(task.id or ""),
                        "text": title,
                        "done": bool(task.done),
                        "assignee": str(task.assignee or ""),
                    }
                )
        rows.append({"change_id": cid, "tasks": tasks})

    def stamp(cid: str) -> float:
        try:
            return (folder / cid).stat().st_mtime
        except OSError:
            return 0.0

    pending = [
        row for row in rows if row["tasks"] and any(not task["done"] for task in row["tasks"])
    ]
    pool = pending or rows
    pool.sort(key=lambda row: stamp(row["change_id"]), reverse=True)
    chosen = pool[0]
    text = _plain(change_dir(root, chosen["change_id"]) / "request.md")
    if not text:
        text = _plain(change_dir(root, chosen["change_id"]) / "proposal.md")
    done = bool(chosen["tasks"]) and all(task["done"] for task in chosen["tasks"])
    request = {
        "text": text or chosen["change_id"],
        "status": "completed" if done else "in_progress",
    }
    return rows, request


def _shared_folder(store: BotStore, label: str, rows: list[dict[str, Any]]) -> Path | None:
    """Group folder, or the one directory every member of the group works in."""
    workspace, phone = store.group_workspace_info(label) if label else ("", False)
    if phone:
        return None
    if workspace:
        return Path(workspace)
    found: list[Path] = []
    for row in rows:
        raw = str(row.get("workspace") or "").strip()
        if not raw:
            continue
        path = Path(raw)
        try:
            if path.is_dir():
                found.append(path.resolve())
        except OSError:
            continue
    if len(set(found)) != 1:
        return None
    return found[0]


def board_view(profile: str, group: str) -> dict[str, Any]:
    """Todos, shared SDD tasks, and the main request for this group."""
    label = slug_group(group)
    store = BotStore(profile)
    rows = [
        row
        for row in store.list_bots()
        if slug_group(str(row.get("group") or "")) == label and str(row.get("id") or "")
    ]
    agents: list[dict[str, Any]] = []
    for row in rows:
        bot_id = str(row.get("id") or "")
        agents.append(
            {
                "id": bot_id,
                "name": str(row.get("name") or bot_id),
                "items": items_as_dicts(get_todos(profile, "bot-" + bot_id)),
            }
        )
    agents.sort(key=lambda item: item["name"].lower())
    sdd: list[dict[str, Any]] = []
    request = {"text": "", "status": ""}
    folder = _shared_folder(store, label, rows)
    if folder is not None:
        sdd, request = _sdd_board(folder)
    from core.runtime.session_goal import get_goal

    goal = get_goal(profile, "botgroup-" + label) if label else None
    if goal is not None and goal.objective.strip():
        request = {
            "text": goal.objective.strip()[:500],
            "status": "completed" if goal.status == "complete" else "in_progress",
        }
    return {"agents": agents, "sdd": sdd, "request": request}
