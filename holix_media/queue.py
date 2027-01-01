"""How many image and video generations are waiting.

OpenComfy reports ``queue_ahead`` on the job it just accepted, and
``GET /v1/comfy/generations`` lists the GPU queue. MikroLLM and Hub forward
the job field. They do not forward the list, so a missing list falls back to
generation tasks running in this Holix process.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

_MEDIA_LABELS = frozenset(
    {
        "Генерация изображения",
        "Генерация видео",
        "Image generation",
        "Video generation",
    }
)
_SEEN: dict[str, Any] = {"count": None, "at": 0.0}
_SEEN_MAX_AGE_S = 90.0


@dataclass(frozen=True, slots=True)
class QueueSnapshot:
    """One look at the provider queue. ``total`` includes running and waiting."""

    total: int
    running: int | None = None
    waiting: int | None = None
    jobs: tuple[dict[str, Any], ...] = field(default_factory=tuple)


def queue_sentence(count: int, *, english: bool) -> str:
    """One user-facing line. Presenters keep this line and drop the start note."""
    number = max(0, int(count))
    if english:
        return f"Generation queue now: {number}."
    return f"Сейчас в очереди на генерацию: {number}."


def count_from_job_payload(data: dict[str, Any] | None) -> int | None:
    """Queue size including this job, from a create or poll payload.

    ``queue_ahead`` is how many generations run before this one. A finished
    or failed payload is not a queue position.
    """
    if not isinstance(data, dict) or "queue_ahead" not in data:
        return None
    status = str(data.get("status") or "").lower()
    if status in {
        "failed",
        "error",
        "cancelled",
        "canceled",
        "completed",
        "succeeded",
        "success",
        "expired",
    }:
        return None
    try:
        ahead = int(data["queue_ahead"])
    except (TypeError, ValueError):
        return None
    return max(0, ahead) + 1


def note_seen(count: int, source: str = "provider") -> None:
    """Remember a fresh provider count for a later ``generation_queue`` call."""
    _SEEN["count"] = max(0, int(count))
    _SEEN["at"] = time.monotonic()
    _SEEN["source"] = source


def recent_seen() -> int | None:
    """Provider count from the last minute and a half, if one was observed."""
    count = _SEEN.get("count")
    if count is None:
        return None
    if time.monotonic() - float(_SEEN.get("at") or 0) > _SEEN_MAX_AGE_S:
        return None
    return int(count)


def clear_seen() -> None:
    _SEEN["count"] = None
    _SEEN["at"] = 0.0
    _SEEN["source"] = ""


def parse_comfy_generations(data: dict[str, Any] | None) -> QueueSnapshot | None:
    """Parse OpenComfy ``GET /v1/comfy/generations``. Other JSON is ignored."""
    if not isinstance(data, dict):
        return None
    comfy = data.get("comfy") if isinstance(data.get("comfy"), dict) else None
    rows = data.get("data") if isinstance(data.get("data"), list) else None
    if comfy is None and rows is None:
        return None
    running = _as_int(comfy.get("in_flight")) if comfy else None
    waiting = _as_int(comfy.get("waiting")) if comfy else None
    jobs: list[dict[str, Any]] = []
    active = 0
    for item in rows or []:
        if not isinstance(item, dict):
            continue
        status = str(item.get("status") or "")
        if status not in {"queued", "in_progress"}:
            continue
        active += 1
        if len(jobs) < 12:
            jobs.append(
                {
                    "id": str(item.get("id") or ""),
                    "status": status,
                    "model": str(item.get("model") or ""),
                    "queue_ahead": item.get("queue_ahead"),
                    "object": str(item.get("object") or ""),
                }
            )
    gpu = (running or 0) + (waiting or 0) if running is not None or waiting is not None else None
    if gpu is None and active == 0:
        return None
    total = max(gpu or 0, active)
    return QueueSnapshot(total=total, running=running, waiting=waiting, jobs=tuple(jobs))


def running_media_tasks() -> list[Any]:
    """Image and video tasks still running in this process, oldest first."""
    try:
        from core.runtime.agent_tasks import get_agent_task_registry
    except ImportError:
        return []
    rows = [
        task
        for task in get_agent_task_registry().list_running()
        if (getattr(task, "description", "") or "") in _MEDIA_LABELS
    ]
    rows.sort(key=lambda task: getattr(task, "started_at", 0))
    return rows


async def read_provider_queue(providers: list[Any]) -> QueueSnapshot | None:
    """GET the GPU queue from each usable provider. The busiest answer wins."""
    from holix_media.http import HttpxTransport
    from holix_media.providers import _auth_headers, _join_api

    best: QueueSnapshot | None = None
    seen: set[str] = set()
    transport = HttpxTransport()
    for spec in providers:
        if not getattr(spec, "is_usable", False):
            continue
        base = getattr(spec, "resolved_base_url", "") or getattr(spec, "base_url", "")
        url = _join_api(base, "/comfy/generations")
        if url in seen:
            continue
        seen.add(url)
        try:
            data = await transport.get_json(url, headers=_auth_headers(spec), timeout=3)
        except Exception:
            continue
        parsed = parse_comfy_generations(data)
        if parsed is None:
            continue
        if best is None or parsed.total > best.total:
            best = parsed
    return best


def format_queue_report(
    *,
    count: int,
    english: bool,
    source: str,
    local: list[Any],
    gpu: QueueSnapshot | None,
) -> str:
    """Text for ``generation_queue``. The first line is what the user should hear."""
    lines = [queue_sentence(count, english=english), f"source={source}"]
    if gpu is not None and gpu.running is not None:
        waiting = 0 if gpu.waiting is None else gpu.waiting
        if english:
            lines.append(f"GPU running={gpu.running} waiting={waiting}")
        else:
            lines.append(f"GPU выполняется={gpu.running} ожидает={waiting}")
    if gpu is not None and gpu.jobs:
        lines.append("GPU jobs:")
        for job in gpu.jobs:
            lines.append(
                f"- {job['id']} {job['status']} model={job['model']} "
                f"queue_ahead={job['queue_ahead']}"
            )
    if local:
        lines.append("Holix:")
        for task in local:
            lines.append(f"- {task.task_id} {task.age_seconds()}s — {task.description}")
    elif english:
        lines.append("Holix: no running generation tasks.")
    else:
        lines.append("Holix: нет выполняющихся генераций.")
    if english:
        lines.append("Tell the user the first line.")
    else:
        lines.append("Сообщи пользователю первую строку.")
    return "\n".join(lines)


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
