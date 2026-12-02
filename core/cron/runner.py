"""Execute a single cron job via the Holix agent."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import UTC, datetime
from typing import Any

from core.cron import active_runs
from core.cron.delivery import delivery_channel, telegram_html_body
from core.cron.expressions import format_next_run_iso
from core.cron.models import CronJob
from core.cron.notifier import (
    format_status_message,
    send_max_notification,
    send_telegram_notification,
)
from core.cron.session_sync import persist_cron_result
from core.cron.store import CronStore, runs_log_path
from core.di import create_agent, resolve_runtime_config
from core.presenters.final_content import resolve_messenger_final_content
from core.profile import ProfileManager

logger = logging.getLogger(__name__)


async def _recent_conversation_ids(agent: Any) -> list[str]:
    memory = getattr(agent, "memory", None) if agent else None
    if memory is None or not hasattr(memory, "list_recent_conversations"):
        return []
    try:
        rows = await memory.list_recent_conversations(limit=50)
    except Exception:
        return []
    return [str(r.get("conversation_id") or "") for r in rows if r.get("conversation_id")]


async def _notify_job_result(job: CronJob, message: str, *, html: bool = False) -> None:
    """Deliver cron output to Telegram and/or MAX (not Studio — JSON session)."""
    text = (message or "").strip()
    if not text:
        return
    channel = delivery_channel(job)
    if channel == "telegram" and job.notify_chat_id:
        tg_text = text if html else telegram_html_body(f"Cron · {job.name or job.id}", text)
        await send_telegram_notification(
            chat_id=job.notify_chat_id,
            message=tg_text,
            profile=job.profile,
            parse_mode="HTML",
        )
    if channel == "max" and (job.notify_max_user_id or job.notify_max_chat_id):
        max_text = text
        if html:
            max_text = (
                text.replace("<b>", "**")
                .replace("</b>", "**")
                .replace("<code>", "`")
                .replace("</code>", "`")
                .replace("<i>", "_")
                .replace("</i>", "_")
            )
        await send_max_notification(
            max_text,
            user_id=job.notify_max_user_id,
            chat_id=job.notify_max_chat_id,
            profile=job.profile,
        )


def _append_run_log(profile: str, line: str) -> None:
    path = runs_log_path(profile)
    path.parent.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
    with path.open("a", encoding="utf-8") as f:
        f.write(f"[{ts}] {line}\n")


async def _gather_agent_status(agent: Any | None) -> dict:
    """Collect current agent status information."""
    status = {
        "session_name": "unknown",
        "model": "unknown",
        "profile": "default",
        "mode": "unknown",
        "active_tasks": [],
    }

    if not agent:
        return status

    try:
        status["model"] = getattr(agent, "model", "unknown") or "unknown"
    except Exception:
        pass

    try:
        cfg = getattr(agent, "config", None)
        if cfg:
            status["profile"] = getattr(cfg, "profile", "default") or "default"
            status["mode"] = getattr(cfg, "execution_mode", "unknown") or "unknown"
    except Exception:
        pass

    try:
        conv_id = getattr(agent, "conversation_id", None)
        if conv_id:
            status["session_name"] = conv_id
    except Exception:
        pass

    try:
        if hasattr(agent, "context") and agent.context:
            ctx = agent.context
            if hasattr(ctx, "active_tasks"):
                status["active_tasks"] = ctx.active_tasks
            elif hasattr(ctx, "pending_tasks"):
                status["active_tasks"] = ctx.pending_tasks
    except Exception:
        pass

    try:
        if hasattr(agent, "memory") and agent.memory:
            mem = agent.memory
            if hasattr(mem, "get_recent"):
                recent = mem.get_recent(limit=5)
                tasks = [r.get("content", "")[:50] for r in recent if r.get("type") == "task"]
                if tasks:
                    status["active_tasks"] = tasks
    except Exception:
        pass

    return status


async def _run_agent_task(agent: Any, job: CronJob, *, prompt: str) -> str:
    """Run agent in headless cron mode; returns final assistant text."""
    run_conv = job.conversation_id()
    guard = getattr(getattr(agent, "tools", None), "_action_guard", None)

    if guard is not None:
        async with guard.background_auto_approve():
            return await agent.run(
                user_input=prompt,
                conversation_id=run_conv,
                execution_mode="react",
            )
    return await agent.run(
        user_input=prompt,
        conversation_id=run_conv,
        execution_mode="react",
    )


async def run_cron_job(job: CronJob, *, force: bool = False, trigger: str = "schedule") -> None:
    """Run one cron job; updates store with status and schedules next run.

    ``force=True`` runs even when the job is disabled (Studio «Run now»).
    """
    store = CronStore(job.profile)
    current = store.get(job.id)
    if current is None:
        return
    if not force and not current.enabled:
        return
    if current.last_status == "running" or active_runs.is_active(job.id):
        logger.warning("Cron job %s already running, skip", job.id)
        return

    cancel_ev = active_runs.begin(job.id)
    current_task = asyncio.current_task()
    if current_task is not None:
        active_runs.register_task(job.id, current_task)

    job = current
    job.last_status = "running"
    job.last_error = None
    store.update(job)
    started_at_iso = datetime.now(UTC).replace(microsecond=0).isoformat()
    _append_run_log(job.profile, f"START {job.id} {job.name!r} trigger={trigger}")

    started = time.monotonic()
    container = None
    response_text = ""
    try:
        if cancel_ev.is_set():
            job.last_status = "cancelled"
            return

        from dataclasses import replace

        config = ProfileManager().load_profile(job.profile)
        gate_output = ""
        if (job.gate or "").strip():
            from core.cron.gate import evaluate_gate

            workspace = str(getattr(config, "workspace_root", "") or "") or None
            decision = await evaluate_gate(job.gate, cwd=workspace)
            if decision.skip:
                job.last_status = "skipped"
                job.last_error = None
                response_text = decision.reason
                _append_run_log(job.profile, f"GATE {job.id}: {decision.reason}")
                return
            gate_output = decision.output
        runtime = resolve_runtime_config(config)
        if job.model_override:
            runtime = replace(runtime, model=job.model_override)
        agent, container = await create_agent(runtime)
        run_conv = job.conversation_id()
        recent_ids = await _recent_conversation_ids(agent)

        if job.notify_chat_id and "status" in job.task.lower():
            status = await _gather_agent_status(agent)
            ts = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
            message = format_status_message(
                session_name=status["session_name"],
                model=status["model"],
                profile=status["profile"],
                mode=status["mode"],
                active_tasks=status["active_tasks"] or None,
                timestamp=ts,
            )
            await _notify_job_result(job, message, html=True)
            response_text = message
            job.last_result = await persist_cron_result(
                agent,
                job,
                response=response_text,
                run_conversation_id=run_conv,
                recent_ids=recent_ids,
            )
            job.last_status = "success"
            job.last_error = None
        else:
            skills_hint = ""
            if job.skills:
                skills_hint = f"\n\nPreferred skills: {', '.join(job.skills)}."
            gate_hint = f"\n\nGate command output:\n{gate_output}" if gate_output else ""
            prompt = (
                f"[Scheduled cron job: {job.name}]\n\n"
                f"{job.task}\n\n"
                "This is an automated background run. Complete the task and summarize results."
                f"{skills_hint}{gate_hint}"
            )
            if cancel_ev.is_set():
                job.last_status = "cancelled"
                return
            response_text = await _run_agent_task(agent, job, prompt=prompt)
            job.last_result = await persist_cron_result(
                agent,
                job,
                response=response_text,
                run_conversation_id=run_conv,
                recent_ids=recent_ids,
            )
            job.last_status = "success"
            job.last_error = None

            deliverable = resolve_messenger_final_content(response_text)
            if deliverable.strip() and delivery_channel(job) in {"telegram", "max"}:
                await _notify_job_result(job, deliverable)

        if response_text.strip():
            preview = response_text.strip().replace("\n", " ")[:240]
            _append_run_log(job.profile, f"RESULT {job.id}: {preview}")

    except asyncio.CancelledError:
        job.last_status = "cancelled"
        job.last_error = None
        _append_run_log(job.profile, f"CANCELLED {job.id}")
        raise
    except Exception as e:
        logger.exception("Cron job %s failed", job.id)
        if cancel_ev.is_set():
            job.last_status = "cancelled"
            job.last_error = None
        else:
            job.last_status = "error"
            job.last_error = str(e)[:2000]
        _append_run_log(job.profile, f"ERROR {job.id}: {e}")

        if delivery_channel(job) in {"telegram", "max"}:
            try:
                error_msg = f"Job {job.id} failed:\n{str(e)[:200]}"
                await _notify_job_result(job, error_msg)
            except Exception:
                pass
    finally:
        active_runs.clear(job.id)
        if container is not None:
            try:
                await container.close()
            except Exception:
                pass
        job.last_run_at = datetime.now(UTC).isoformat()
        job.last_duration_s = round(time.monotonic() - started, 2)
        job.run_count += 1
        try:
            job.next_run_at = format_next_run_iso(job.cron_expression)
        except ValueError:
            job.next_run_at = None
        store.update(job)
        _append_run_log(
            job.profile,
            f"END {job.id} status={job.last_status} duration={job.last_duration_s}s",
        )
        try:
            from core.cron.history import record_run

            preview = (response_text or job.last_result or "").strip().replace("\n", " ")
            record_run(
                job.profile,
                job_id=job.id,
                job_name=job.name or "",
                status=str(job.last_status or "unknown"),
                started_at=started_at_iso,
                finished_at=job.last_run_at,
                duration_s=job.last_duration_s,
                error=job.last_error,
                result_preview=preview[:2000] if preview else None,
                trigger=trigger,
            )
        except Exception:
            logger.debug("cron history record failed", exc_info=True)
