"""Fact validity, the current-facts block, and the nightly review draft."""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

import pytest
from core.memory.consolidate import (
    apply_nightly_draft,
    build_review_draft,
    consolidate_profile,
    load_review_queue,
    stamp_due,
)
from core.memory.core_block import (
    CORE_MAX_CHARS,
    clip_core_block,
    format_memory_preamble,
    save_core_block,
)
from core.tools.core_memory import CoreMemoryTool
from core.tools.lazy_schema import CORE_TOOL_NAMES
from core.tools.review_memory import _catalog_block
from core.tools.slot_policy import PLAN_MODE_BLOCKED, tool_allowed_for_slot


@pytest.fixture
async def ltm():
    from core.di.runtime_config import HolixRuntimeConfig
    from core.memory.facade import MemoryFacade

    temp = tempfile.mkdtemp()
    cfg = HolixRuntimeConfig.from_settings().with_overrides(
        memory_db_path=f"{temp}/memory.db",
        vector_db_path=f"{temp}/vector_db",
        ltm_db_path=f"{temp}/ltm.db",
        enable_long_term_memory=True,
        auto_summarize_conversations=False,
    )
    manager = MemoryFacade(cfg)
    await manager.initialize_db()
    try:
        yield manager
    finally:
        shutil.rmtree(temp, ignore_errors=True)


def _profile(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    root = tmp_path / "profile"

    def _dir(name: str | None = None, **_kwargs: object) -> Path:
        path = root / (name or "default")
        path.mkdir(parents=True, exist_ok=True)
        return path

    monkeypatch.setattr("core.profile.names.profile_dir_for_name", _dir)


@pytest.mark.asyncio
async def test_replacing_a_fact_keeps_the_old_value(ltm, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("core.memory.semantic._now", lambda: "2026-01-01T00:00:00+00:00")
    await ltm.store_fact(
        "gateway_port",
        "8001",
        source="chat-a",
        conversation_id="chat-a",
        message_ref="m4",
    )
    monkeypatch.setattr("core.memory.semantic._now", lambda: "2026-06-01T00:00:00+00:00")
    await ltm.store_fact(
        "gateway_port",
        "8765",
        source="chat-b",
        conversation_id="chat-b",
        message_ref="m9",
    )

    current = await ltm.semantic.get_fact("gateway_port")
    assert current is not None
    assert current["content"] == "8765"
    assert current["conversation_id"] == "chat-b"
    assert current["message_ref"] == "m9"
    assert current["valid_until"] == ""

    history = await ltm.semantic.list_history("gateway_port")
    assert history[0]["content"] == "8001"
    assert history[0]["valid_until"] == "2026-06-01T00:00:00+00:00"
    assert history[0]["message_ref"] == "m4"

    march = await ltm.semantic.fact_as_of("gateway_port", "2026-03-01T00:00:00+00:00")
    assert march is not None
    assert march["content"] == "8001"
    later = await ltm.semantic.fact_as_of("gateway_port", "2026-07-01T00:00:00+00:00")
    assert later is not None
    assert later["content"] == "8765"

    facts = await ltm.semantic.get_all_facts()
    assert [row["content"] for row in facts if row["key"] == "gateway_port"] == ["8765"]

    await ltm.semantic.store_fact("gateway_port", "8765", source="chat-b")
    assert len(await ltm.semantic.list_history("gateway_port")) == 1
    kept = await ltm.semantic.get_fact("gateway_port")
    assert kept is not None
    assert kept["message_ref"] == "m9"

    assert await ltm.semantic.delete_fact("gateway_port") is True
    assert await ltm.semantic.list_history("gateway_port") == []


def test_catalog_names_the_source_conversation() -> None:
    text = _catalog_block(
        1,
        {
            "kind": "semantic",
            "key": "gateway_port",
            "content": "8765",
            "updated_at": "2026-06-01T00:00:00",
            "conversation_id": "chat-b",
            "message_ref": "m9",
        },
        ru=True,
        current="",
    )
    assert "chat-b" in text
    assert "m9" in text
    assert "Источник" in text


def test_core_block_is_capped_and_enters_the_preamble(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _profile(monkeypatch, tmp_path)
    saved = save_core_block("default", "x" * (CORE_MAX_CHARS + 40))
    assert len(saved) == CORE_MAX_CHARS
    assert saved.endswith("…")
    assert clip_core_block("port 8765") == "port 8765"
    preamble = format_memory_preamble("default")
    assert "port" not in preamble
    assert "Current facts" in preamble
    assert saved[:20] in preamble


@pytest.mark.asyncio
async def test_core_memory_propose_writes_after_yes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _profile(monkeypatch, tmp_path)

    class _Bridge:
        async def ask_user(self, name, question, *, context="", questions=None):
            return json.dumps({"core_memory": ["yes"]})

    monkeypatch.setattr("core.tools.core_memory._resolve_bridge", lambda: _Bridge())
    monkeypatch.setattr("core.tools.core_memory._locale", lambda _profile: "en")
    raw = await CoreMemoryTool().execute(action="propose", text="gateway 127.0.0.1:8765")
    payload = json.loads(raw)
    assert payload["stored"] is True
    assert "8765" in format_memory_preamble("default")


@pytest.mark.asyncio
async def test_core_memory_propose_does_not_write_without_a_question(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _profile(monkeypatch, tmp_path)
    raw = await CoreMemoryTool().execute(action="propose", text="gateway 127.0.0.1:8765")
    payload = json.loads(raw)
    assert payload["ok"] is False
    assert payload["code"] == "no_bridge"
    assert format_memory_preamble("default") == ""


def test_nightly_draft_flags_a_duplicate_and_does_not_delete() -> None:
    items = [
        {
            "kind": "semantic",
            "key": "tea_old",
            "content": "User drinks tea every morning",
            "updated_at": "2026-01-01",
        },
        {
            "kind": "semantic",
            "key": "tea_new",
            "content": "User drinks tea every morning",
            "updated_at": "2026-03-01",
        },
    ]
    draft = build_review_draft(items)
    assert [row["key"] for row in draft] == ["tea_old"]
    assert draft[0]["suggestion"] == "forget"
    merged = apply_nightly_draft(
        [
            {
                "kind": "semantic",
                "key": "tea_old",
                "content": "User drinks tea every morning",
                "suggestion": "keep",
                "reason": "no conflict found",
            }
        ],
        draft,
    )
    assert merged[0]["suggestion"] == "forget"
    assert merged[0]["from_nightly"] is True
    changed = apply_nightly_draft(
        [
            {
                "kind": "semantic",
                "key": "tea_old",
                "content": "User drinks coffee",
                "suggestion": "keep",
            }
        ],
        draft,
    )
    assert changed[0]["suggestion"] == "keep"


@pytest.mark.asyncio
async def test_consolidate_profile_writes_the_queue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _profile(monkeypatch, tmp_path)

    async def _facts(_profile_name: str) -> list[dict]:
        return [
            {
                "kind": "semantic",
                "key": "tea_old",
                "content": "User drinks tea every morning",
                "updated_at": "2026-01-01",
            },
            {
                "kind": "semantic",
                "key": "tea_new",
                "content": "User drinks tea every morning",
                "updated_at": "2026-03-01",
            },
        ]

    monkeypatch.setattr("core.memory.consolidate.load_keyed_facts", _facts)
    result = await consolidate_profile("default")
    assert result["flagged"] == 1
    queued = load_review_queue("default")
    assert queued[0]["key"] == "tea_old"
    assert stamp_due("default", now=0) is False


def test_memory_tools_are_core_and_blocked_in_plan_mode() -> None:
    for name in ("remember_fact", "core_memory"):
        assert name in CORE_TOOL_NAMES
        assert name in PLAN_MODE_BLOCKED
        assert tool_allowed_for_slot(name, "main")
        assert not tool_allowed_for_slot(name, "coder")
