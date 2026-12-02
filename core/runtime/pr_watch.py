"""Watch one pull request from a chat and wake that chat when it needs work.

Green checks do not wake the model. A new failing check, or a new review
comment, does. Telegram and MAX watches run in the gateway immediately.
A TUI watch waits briefly for that window to claim it, then the gateway runs
the turn so a closed terminal still fixes the PR.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger(__name__)

_MIN_POLL_S = 180
_HOST_CLAIM_S = 90
_FAIL = {"FAILURE", "CANCELLED", "TIMED_OUT", "STARTUP_FAILURE", "ERROR", "FAILED"}
_OK = {"SUCCESS", "NEUTRAL", "SKIPPED", "COMPLETED"}
_REF = re.compile(
    r"(?:https?://github\.com/)?"
    r"(?P<repo>[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100})"
    r"(?:/pull/|#)(?P<num>\d{1,10})"
)
_NUM = re.compile(r"^(?:#)?(?P<num>\d+)$")
_lock = asyncio.Lock()
_running: set[str] = set()
_poll_task: asyncio.Task[None] | None = None


def schedule_poll() -> None:
    """Start one poll if a watch exists and a poll is not already running."""
    global _poll_task
    if _poll_task is not None and not _poll_task.done():
        return
    if not _any_enabled():
        return
    _poll_task = asyncio.create_task(poll_pr_watches(), name="pr-watch-poll")


def _any_enabled() -> bool:
    try:
        from core.profile import ProfileManager

        names = list(ProfileManager().list_profiles())
    except Exception:
        logger.debug("pr watch profile list failed", exc_info=True)
        return False
    for profile in names:
        try:
            if any(watch.enabled for watch in _read(profile)):
                return True
        except Exception:
            logger.debug("pr watch read failed for %s", profile, exc_info=True)
    return False


@dataclass
class PrComment:
    cid: str
    author: str
    body: str


@dataclass
class PrSnapshot:
    failing: list[str] = field(default_factory=list)
    comments: list[PrComment] = field(default_factory=list)
    title: str = ""
    url: str = ""
    state: str = ""


@dataclass
class PrWatch:
    id: str
    profile: str
    conversation_id: str
    repo: str
    number: int
    workspace: str = ""
    delivery: str = "host"  # host | gateway
    notify_chat_id: int | None = None
    notify_max_user_id: int | None = None
    notify_max_chat_id: int | None = None
    enabled: bool = True
    baseline_done: bool = False
    failing: list[str] = field(default_factory=list)
    seen_comment_ids: list[str] = field(default_factory=list)
    pending_prompt: str = ""
    pending_at: str = ""
    last_polled_at: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "profile": self.profile,
            "conversation_id": self.conversation_id,
            "repo": self.repo,
            "number": self.number,
            "workspace": self.workspace,
            "delivery": self.delivery,
            "notify_chat_id": self.notify_chat_id,
            "notify_max_user_id": self.notify_max_user_id,
            "notify_max_chat_id": self.notify_max_chat_id,
            "enabled": self.enabled,
            "baseline_done": self.baseline_done,
            "failing": list(self.failing),
            "seen_comment_ids": list(self.seen_comment_ids),
            "pending_prompt": self.pending_prompt,
            "pending_at": self.pending_at,
            "last_polled_at": self.last_polled_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PrWatch:
        return cls(
            id=str(data.get("id") or ""),
            profile=str(data.get("profile") or "default"),
            conversation_id=str(data.get("conversation_id") or "default"),
            repo=str(data.get("repo") or ""),
            number=int(data.get("number") or 0),
            workspace=str(data.get("workspace") or ""),
            delivery=str(data.get("delivery") or "host"),
            notify_chat_id=data.get("notify_chat_id"),
            notify_max_user_id=data.get("notify_max_user_id"),
            notify_max_chat_id=data.get("notify_max_chat_id"),
            enabled=bool(data.get("enabled", True)),
            baseline_done=bool(data.get("baseline_done")),
            failing=[str(x) for x in (data.get("failing") or [])],
            seen_comment_ids=[str(x) for x in (data.get("seen_comment_ids") or [])],
            pending_prompt=str(data.get("pending_prompt") or ""),
            pending_at=str(data.get("pending_at") or ""),
            last_polled_at=str(data.get("last_polled_at") or ""),
        )


def _store_path(profile: str):
    from core.profile import ProfileManager
    from core.profile.names import validate_profile_name

    root = ProfileManager().get_profile_dir(validate_profile_name(profile))
    path = root / "data" / "pr_watches.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _read(profile: str) -> list[PrWatch]:
    path = _store_path(profile)
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    rows = data.get("watches") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return []
    return [PrWatch.from_dict(row) for row in rows if isinstance(row, dict)]


def _write(profile: str, watches: list[PrWatch]) -> None:
    path = _store_path(profile)
    path.write_text(
        json.dumps({"watches": [w.as_dict() for w in watches]}, indent=2),
        encoding="utf-8",
    )


def _mutate(profile: str, fn) -> Any:
    path = _store_path(profile)
    lock = path.with_suffix(".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    fh = open(lock, "a+", encoding="utf-8")
    try:
        try:
            import fcntl

            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        except (ImportError, OSError):
            pass
        watches = _read(profile)
        result = fn(watches)
        _write(profile, watches)
        return result
    finally:
        try:
            import fcntl

            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        except (ImportError, OSError):
            pass
        fh.close()


def list_watches(profile: str) -> list[PrWatch]:
    return _read(profile)


def watch_for_conversation(profile: str, conversation_id: str) -> PrWatch | None:
    for watch in _read(profile):
        if watch.conversation_id == conversation_id and watch.enabled:
            return watch
    return None


def parse_pr_ref(text: str) -> tuple[str, int] | None:
    raw = (text or "").strip()
    match = _REF.search(raw)
    if match:
        return match.group("repo"), int(match.group("num"))
    num = _NUM.match(raw)
    if num:
        return "", int(num.group("num"))
    return None


def bind_watch(
    profile: str,
    conversation_id: str,
    *,
    repo: str,
    number: int,
    workspace: str = "",
    notify_chat_id: int | None = None,
    notify_max_user_id: int | None = None,
    notify_max_chat_id: int | None = None,
) -> PrWatch:
    import uuid

    delivery = "gateway" if (notify_chat_id or notify_max_user_id or notify_max_chat_id) else "host"

    def apply(watches: list[PrWatch]) -> PrWatch:
        watches[:] = [w for w in watches if w.conversation_id != conversation_id]
        watch = PrWatch(
            id=uuid.uuid4().hex[:12],
            profile=profile,
            conversation_id=conversation_id,
            repo=repo,
            number=number,
            workspace=workspace,
            delivery=delivery,
            notify_chat_id=notify_chat_id,
            notify_max_user_id=notify_max_user_id,
            notify_max_chat_id=notify_max_chat_id,
        )
        watches.append(watch)
        return watch

    return _mutate(profile, apply)


def unbind_watch(profile: str, conversation_id: str) -> bool:
    def apply(watches: list[PrWatch]) -> bool:
        before = len(watches)
        watches[:] = [w for w in watches if w.conversation_id != conversation_id]
        return len(watches) != before

    return bool(_mutate(profile, apply))


def _conclusion(check: dict[str, Any]) -> str:
    raw = check.get("conclusion") or check.get("state") or ""
    return str(raw).upper()


def _check_name(check: dict[str, Any]) -> str:
    return str(check.get("name") or check.get("context") or "check")


def parse_pr_view(payload: dict[str, Any]) -> PrSnapshot:
    failing: list[str] = []
    for check in payload.get("statusCheckRollup") or []:
        if not isinstance(check, dict):
            continue
        conclusion = _conclusion(check)
        if conclusion in _FAIL:
            failing.append(_check_name(check))
        elif conclusion in _OK or not conclusion:
            continue
    comments: list[PrComment] = []
    for item in payload.get("comments") or []:
        if isinstance(item, dict) and item.get("id") and (item.get("body") or "").strip():
            author = item.get("author") if isinstance(item.get("author"), dict) else {}
            comments.append(
                PrComment(
                    cid=str(item["id"]),
                    author=str((author or {}).get("login") or ""),
                    body=str(item.get("body") or "").strip(),
                )
            )
    for item in payload.get("reviews") or []:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        body = str(item.get("body") or "").strip()
        if not body:
            continue
        author = item.get("author") if isinstance(item.get("author"), dict) else {}
        comments.append(
            PrComment(
                cid=f"review-{item['id']}",
                author=str((author or {}).get("login") or ""),
                body=body,
            )
        )
    return PrSnapshot(
        failing=sorted(set(failing)),
        comments=comments,
        title=str(payload.get("title") or ""),
        url=str(payload.get("url") or ""),
        state=str(payload.get("state") or ""),
    )


def decide_wake(watch: PrWatch, snap: PrSnapshot) -> str | None:
    """Prompt to send, or None. The first snapshot only records a baseline."""
    if not watch.baseline_done:
        return None
    seen = set(watch.seen_comment_ids)
    fresh = [c for c in snap.comments if c.cid not in seen]
    failing_changed = snap.failing != sorted(watch.failing)
    if snap.failing and failing_changed:
        lines = [
            f"[PR watch {watch.repo}#{watch.number}]",
            f"Failing checks: {', '.join(snap.failing)}.",
        ]
        if snap.url:
            lines.append(snap.url)
        lines.append(
            "Continue this session. Fix the failures on this pull request, "
            "push, and reply on the PR. Do not open a new pull request. "
            "If the checks are still running, wait for them instead of pushing again."
        )
        return "\n".join(lines)
    if fresh:
        chunks = []
        for comment in fresh[:8]:
            who = comment.author or "someone"
            chunks.append(f"{who}: {comment.body[:800]}")
        lines = [
            f"[PR watch {watch.repo}#{watch.number}]",
            "New review comments:",
            *chunks,
        ]
        if snap.url:
            lines.append(snap.url)
        lines.append(
            "Continue this session. Address these comments on this pull request "
            "and reply. Do not open a new pull request."
        )
        return "\n".join(lines)
    return None


def apply_snapshot(watch: PrWatch, snap: PrSnapshot, prompt: str | None) -> None:
    watch.baseline_done = True
    watch.failing = list(snap.failing)
    ids = list(watch.seen_comment_ids)
    for comment in snap.comments:
        if comment.cid not in ids:
            ids.append(comment.cid)
    watch.seen_comment_ids = ids[-200:]
    watch.last_polled_at = datetime.now(UTC).isoformat()
    if prompt:
        watch.pending_prompt = prompt
        watch.pending_at = watch.last_polled_at


def claim_host_prompt(profile: str, conversation_id: str) -> str | None:
    """Take a pending TUI prompt once. The gateway uses the same claim."""

    def apply(watches: list[PrWatch]) -> str | None:
        for watch in watches:
            if watch.conversation_id != conversation_id or watch.delivery != "host":
                continue
            text = (watch.pending_prompt or "").strip()
            if not text:
                continue
            watch.pending_prompt = ""
            watch.pending_at = ""
            return text
        return None

    return _mutate(profile, apply)


def pr_prompt_block(profile: str | None, conversation_id: str | None) -> str:
    watch = watch_for_conversation(profile or "default", conversation_id or "default")
    if watch is None:
        return ""
    return (
        "## Pull request\n"
        f"This session watches {watch.repo}#{watch.number}. "
        "When a wake-up names failing checks or review comments, fix them on "
        "that pull request and reply there. Green checks do not need a turn."
    )


def _due(watch: PrWatch, *, now: datetime) -> bool:
    if not watch.enabled or not watch.repo or not watch.number:
        return False
    if not watch.last_polled_at:
        return True
    try:
        last = datetime.fromisoformat(watch.last_polled_at)
    except ValueError:
        return True
    if last.tzinfo is None:
        last = last.replace(tzinfo=UTC)
    return (now - last).total_seconds() >= _MIN_POLL_S


def _pending_age(watch: PrWatch, *, now: datetime) -> float | None:
    if not watch.pending_prompt or not watch.pending_at:
        return None
    try:
        started = datetime.fromisoformat(watch.pending_at)
    except ValueError:
        return None
    if started.tzinfo is None:
        started = started.replace(tzinfo=UTC)
    return (now - started).total_seconds()


def _take_prompt(
    profile: str,
    watch_id: str,
    *,
    snap: PrSnapshot | None,
    failed: bool,
    now: datetime,
) -> str | None:
    """Record a poll and claim a prompt the gateway should run now."""

    def apply(watches: list[PrWatch]) -> str | None:
        current = next((w for w in watches if w.id == watch_id), None)
        if current is None:
            return None
        if failed:
            current.last_polled_at = now.isoformat()
        elif snap is not None:
            prompt = decide_wake(current, snap)
            apply_snapshot(current, snap, prompt)
        age = _pending_age(current, now=now)
        ready = current.delivery == "gateway" or (age is not None and age >= _HOST_CLAIM_S)
        text = (current.pending_prompt or "").strip()
        if text and ready:
            current.pending_prompt = ""
            current.pending_at = ""
            return text
        return None

    return _mutate(profile, apply)


async def fetch_pr_view(watch: PrWatch) -> dict[str, Any]:
    proc = await asyncio.create_subprocess_exec(
        "gh",
        "pr",
        "view",
        str(watch.number),
        "--repo",
        watch.repo,
        "--json",
        "state,title,url,statusCheckRollup,comments,reviews",
        cwd=watch.workspace or None,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=os.environ.copy(),
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=25)
    except TimeoutError:
        proc.kill()
        raise RuntimeError("gh pr view timed out") from None
    if proc.returncode != 0:
        detail = stderr.decode("utf-8", errors="replace").strip()[:400]
        raise RuntimeError(detail or f"gh exit {proc.returncode}")
    data = json.loads(stdout.decode("utf-8", errors="replace") or "{}")
    if not isinstance(data, dict):
        raise RuntimeError("gh pr view did not return an object")
    return data


async def poll_pr_watches(*, fetch=None, runner=None) -> None:
    """One pass across every profile. Safe to call from the cron tick."""
    if _lock.locked():
        return
    async with _lock:
        from core.profile import ProfileManager

        fetcher = fetch or fetch_pr_view
        now = datetime.now(UTC)
        profiles = []
        try:
            profiles = list(ProfileManager().list_profiles())
        except Exception:
            logger.debug("pr watch profile list failed", exc_info=True)
            return
        for profile in profiles:
            for watch in _read(profile):
                snap: PrSnapshot | None = None
                failed = False
                if _due(watch, now=now):
                    try:
                        payload = await fetcher(watch)
                        snap = parse_pr_view(payload)
                    except Exception as exc:
                        logger.info("pr watch %s poll failed: %s", watch.id, exc)
                        failed = True
                text = _take_prompt(profile, watch.id, snap=snap, failed=failed, now=now)
                if text and watch.id not in _running:
                    _running.add(watch.id)
                    task = asyncio.create_task(
                        _run_wake(profile, watch.id, text, runner=runner),
                        name=f"pr-watch-{watch.id}",
                    )
                    task.add_done_callback(lambda _t, wid=watch.id: _running.discard(wid))


async def _run_wake(profile: str, watch_id: str, prompt: str, *, runner=None) -> None:
    watches = _read(profile)
    watch = next((w for w in watches if w.id == watch_id), None)
    if watch is None:
        return
    if runner is not None:
        await runner(watch, prompt)
        return
    await _run_agent(watch, prompt)


async def _run_agent(watch: PrWatch, prompt: str) -> None:
    from core.cron.notifier import send_max_notification, send_telegram_notification
    from core.di import create_agent, resolve_runtime_config
    from core.presenters.final_content import resolve_messenger_final_content
    from core.profile import ProfileManager

    container = None
    try:
        config = ProfileManager().load_profile(watch.profile)
        runtime = resolve_runtime_config(config)
        agent, container = await create_agent(runtime)
        guard = getattr(getattr(agent, "tools", None), "_action_guard", None)
        if guard is not None:
            async with guard.background_auto_approve():
                response = await agent.run(prompt, conversation_id=watch.conversation_id)
        else:
            response = await agent.run(prompt, conversation_id=watch.conversation_id)
        text = resolve_messenger_final_content(response or "").strip()
        if watch.notify_chat_id and text:
            await send_telegram_notification(
                chat_id=watch.notify_chat_id,
                message=text[:3500],
                profile=watch.profile,
            )
        if text and (watch.notify_max_user_id or watch.notify_max_chat_id):
            await send_max_notification(
                text[:3500],
                user_id=watch.notify_max_user_id,
                chat_id=watch.notify_max_chat_id,
                profile=watch.profile,
            )
    except Exception:
        logger.exception("pr watch %s wake failed", watch.id)
    finally:
        if container is not None:
            try:
                await container.close()
            except Exception:
                pass
