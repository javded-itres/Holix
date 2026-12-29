"""Live progress for an MCP tool call, shown in the dialogue activity list."""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import Any

_KEEP_DONE_S = 8.0


@dataclass
class McpRun:
    run_id: str
    server: str
    tool: str
    profile: str
    conversation_id: str
    message: str = ""
    progress: float = 0.0
    total: float | None = None
    started: float = 0.0
    finished: float = 0.0

    @property
    def running(self) -> bool:
        return self.finished <= 0


class McpProgress:
    def __init__(self) -> None:
        self._runs: dict[str, McpRun] = {}

    def start(self, *, server: str, tool: str, profile: str, conversation_id: str) -> str:
        run_id = uuid.uuid4().hex[:12]
        self._runs[run_id] = McpRun(
            run_id=run_id,
            server=server,
            tool=tool,
            profile=profile or "default",
            conversation_id=conversation_id or "default",
            started=time.time(),
        )
        return run_id

    def update(
        self,
        run_id: str,
        *,
        progress: float = 0.0,
        total: float | None = None,
        message: str = "",
    ) -> None:
        run = self._runs.get(run_id)
        if run is None or not run.running:
            return
        try:
            run.progress = float(progress or 0)
        except (TypeError, ValueError):
            run.progress = 0
        if total is not None:
            try:
                run.total = float(total)
            except (TypeError, ValueError):
                run.total = None
        if message:
            run.message = str(message)[:300]

    def finish(self, run_id: str) -> None:
        run = self._runs.get(run_id)
        if run is None:
            return
        run.finished = time.time()

    def snapshot(self, *, profile: str, conversation_id: str) -> list[dict[str, Any]]:
        now = time.time()
        rows: list[dict[str, Any]] = []
        stale: list[str] = []
        for run_id, run in self._runs.items():
            if run.profile != (profile or "default"):
                continue
            if run.conversation_id != (conversation_id or "default"):
                continue
            if run.finished and now - run.finished > _KEEP_DONE_S:
                stale.append(run_id)
                continue
            rows.append(
                {
                    "id": run.run_id,
                    "server": run.server,
                    "tool": run.tool,
                    "message": run.message,
                    "progress": run.progress,
                    "total": run.total,
                    "running": run.running,
                    "status": "running" if run.running else "finished",
                    "elapsed": max(0, int((run.finished or now) - run.started)),
                    "label": f"{run.server}/{run.tool}",
                }
            )
        for run_id in stale:
            self._runs.pop(run_id, None)
        return rows


_progress = McpProgress()


def get_mcp_progress() -> McpProgress:
    return _progress
