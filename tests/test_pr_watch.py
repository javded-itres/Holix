"""Pull-request watch: baseline, new failures, and host claim. No live gh."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from core.profile.service import ProfileManager
from core.runtime import pr_watch
from core.runtime.pr_watch import (
    PrSnapshot,
    PrWatch,
    bind_watch,
    claim_host_prompt,
    decide_wake,
    parse_pr_ref,
    poll_pr_watches,
    watch_for_conversation,
)


def _isolate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_dir(self, name: str) -> Path:
        path = tmp_path / name
        path.mkdir(parents=True, exist_ok=True)
        return path

    monkeypatch.setattr(ProfileManager, "get_profile_dir", fake_dir)
    monkeypatch.setattr(ProfileManager, "list_profiles", lambda self: ["alice"])


def test_parse_pr_ref() -> None:
    assert parse_pr_ref("https://github.com/acme/app/pull/12") == ("acme/app", 12)
    assert parse_pr_ref("acme/app#3") == ("acme/app", 3)
    assert parse_pr_ref("4") == ("", 4)
    assert parse_pr_ref("not a pr") is None


def test_baseline_and_same_red_do_not_wake() -> None:
    watch = PrWatch(id="1", profile="alice", conversation_id="c", repo="acme/app", number=1)
    snap = PrSnapshot(failing=["lint"], comments=[])
    assert decide_wake(watch, snap) is None
    watch.baseline_done = True
    watch.failing = ["lint"]
    assert decide_wake(watch, snap) is None
    cleared = PrSnapshot(failing=[], comments=[])
    assert decide_wake(watch, cleared) is None


def test_new_failure_and_new_comment_wake() -> None:
    watch = PrWatch(
        id="1",
        profile="alice",
        conversation_id="c",
        repo="acme/app",
        number=1,
        baseline_done=True,
        failing=["lint"],
    )
    snap = PrSnapshot(
        failing=["lint", "test"],
        comments=[],
        url="https://github.com/acme/app/pull/1",
    )
    prompt = decide_wake(watch, snap)
    assert prompt is not None
    assert "test" in prompt
    assert "Do not open a new pull request" in prompt

    from core.runtime.pr_watch import PrComment

    watch.failing = ["lint", "test"]
    watch.seen_comment_ids = []
    comment = PrSnapshot(
        failing=["lint", "test"],
        comments=[PrComment(cid="9", author="sam", body="please rename")],
    )
    text = decide_wake(watch, comment)
    assert text is not None
    assert "please rename" in text


@pytest.mark.asyncio
async def test_poll_baseline_then_host_claim(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(pr_watch, "_MIN_POLL_S", 0)
    bind_watch("alice", "chat", repo="acme/app", number=7)
    payloads = [
        {
            "statusCheckRollup": [{"name": "lint", "conclusion": "FAILURE"}],
            "comments": [],
            "reviews": [],
        },
        {
            "statusCheckRollup": [{"name": "test", "conclusion": "FAILURE"}],
            "comments": [],
            "reviews": [],
        },
    ]

    async def fetch(_watch):
        return payloads.pop(0)

    ran: list[str] = []

    async def runner(_watch, prompt: str) -> None:
        ran.append(prompt)

    await poll_pr_watches(fetch=fetch, runner=runner)
    assert ran == []
    saved = watch_for_conversation("alice", "chat")
    assert saved is not None and saved.baseline_done and saved.failing == ["lint"]

    await poll_pr_watches(fetch=fetch, runner=runner)
    assert ran == []
    pending = watch_for_conversation("alice", "chat")
    assert pending is not None and "test" in pending.pending_prompt
    claimed = claim_host_prompt("alice", "chat")
    assert claimed is not None and "test" in claimed
    assert claim_host_prompt("alice", "chat") is None


@pytest.mark.asyncio
async def test_gateway_watch_runs_immediately(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(pr_watch, "_MIN_POLL_S", 0)
    bind_watch("alice", "tg", repo="acme/app", number=8, notify_chat_id=42)
    state = {"n": 0}

    async def fetch(_watch):
        state["n"] += 1
        name = "lint" if state["n"] == 1 else "build"
        return {
            "statusCheckRollup": [{"name": name, "conclusion": "FAILURE"}],
            "comments": [],
            "reviews": [],
        }

    ran: list[str] = []

    async def runner(_watch, prompt: str) -> None:
        ran.append(prompt)

    await poll_pr_watches(fetch=fetch, runner=runner)
    await poll_pr_watches(fetch=fetch, runner=runner)
    await asyncio.sleep(0)
    assert len(ran) == 1
    assert "build" in ran[0]
    assert watch_for_conversation("alice", "tg").delivery == "gateway"
