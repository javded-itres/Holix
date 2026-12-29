"""Goal steer, session presence, prompt budget, MCP progress, and quote turns."""

from __future__ import annotations

from pathlib import Path

import pytest
from core.mcp.progress import McpProgress
from core.runtime.prompt_budget import soul_budget, soul_warning
from core.runtime.quote_reply import format_quoted_turn
from core.runtime.session_goal import (
    GOAL_MAX_CHARS,
    GoalTooLong,
    continuation_message,
    push_goal_steer,
    start_goal,
    take_limit_notice,
)
from core.runtime.session_presence import drop, peer_warning, peers, touch


def _profile(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    root = tmp_path / "profile"

    def _dir(name: str | None = None, **_kwargs: object) -> Path:
        path = root / (name or "default")
        path.mkdir(parents=True, exist_ok=True)
        return path

    monkeypatch.setattr("core.profile.names.profile_dir_for_name", _dir)


def test_goal_rejects_text_over_8000(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _profile(monkeypatch, tmp_path)
    with pytest.raises(GoalTooLong):
        start_goal("default", "chat", "x" * (GOAL_MAX_CHARS + 1))
    goal = start_goal("default", "chat", "ship it")
    assert goal.objective == "ship it"


def test_goal_steer_is_included_in_the_next_continuation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _profile(monkeypatch, tmp_path)
    monkeypatch.setattr("core.runtime.session_goal.max_continuations", lambda: 2)
    start_goal("default", "chat", "ship the marker")
    assert push_goal_steer("default", "chat", "use the short path") is not None
    message = continuation_message("default", "chat")
    assert message is not None
    assert "use the short path" in message
    assert "ship the marker" in message


def test_goal_limit_notice_is_returned_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _profile(monkeypatch, tmp_path)
    monkeypatch.setattr("core.runtime.session_goal.max_continuations", lambda: 0)
    start_goal("default", "chat", "ship the marker")
    assert continuation_message("default", "chat") is None
    notice = take_limit_notice("default", "chat")
    assert "лимитом продолжений" in notice
    assert take_limit_notice("default", "chat") == ""


def test_presence_warns_about_the_other_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _profile(monkeypatch, tmp_path)
    monkeypatch.setattr("core.runtime.session_presence.time.time", lambda: 1_000.0)
    others = touch("default", "chat", "tui-1", "tui")
    assert others == []
    others = touch("default", "chat", "dialogue-1", "dialogue")
    assert [row["client_id"] for row in others] == ["tui-1"]
    assert "tui" in peer_warning(others)
    monkeypatch.setattr("core.runtime.session_presence.time.time", lambda: 1_091.0)
    assert peers("default", "chat") == []


def test_presence_drop_removes_one_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _profile(monkeypatch, tmp_path)
    touch("default", "chat", "tui-1", "tui")
    touch("default", "chat", "dialogue-1", "dialogue")
    drop("default", "chat", "tui-1")
    left = peers("default", "chat")
    assert [row["client_id"] for row in left] == ["dialogue-1"]


def test_soul_budget_warns_past_200_lines(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "SOUL.md"
    path.write_text("line\n" * 201, encoding="utf-8")
    monkeypatch.setattr("core.profile.soul.soul_path", lambda _profile: path)
    budget = soul_budget(path.read_text(encoding="utf-8"))
    assert budget["over"] is True
    assert "over the load budget" in soul_warning("default")


def test_quote_prefixes_the_agent_turn() -> None:
    text = format_quoted_turn("do this", {"id": "m3", "text": "  hello   there "})
    assert text == "[Цитата m3] hello there\n\ndo this"
    assert format_quoted_turn("do this", None) == "do this"
    long = format_quoted_turn("ok", {"text": "a" * 800})
    assert long.startswith("[Цитата] ")
    assert len(long.split("\n\n", 1)[0]) == len("[Цитата] ") + 500


def test_mcp_progress_snapshot_keeps_a_finished_row_briefly() -> None:
    board = McpProgress()
    run_id = board.start(server="docs", tool="search", profile="p", conversation_id="c")
    board.update(run_id, progress=1, total=4, message="page 1")
    rows = board.snapshot(profile="p", conversation_id="c")
    assert rows[0]["running"] is True
    assert rows[0]["message"] == "page 1"
    assert rows[0]["label"] == "docs/search"
    board.finish(run_id)
    done = board.snapshot(profile="p", conversation_id="c")
    assert done[0]["running"] is False
    assert board.snapshot(profile="other", conversation_id="c") == []


@pytest.mark.asyncio
async def test_mcp_call_skips_progress_when_the_sdk_has_no_parameter() -> None:
    from core.mcp.manager import MCPManager

    seen: dict[str, object] = {}

    class Session:
        async def call_tool(self, name: str, arguments: dict) -> str:
            seen["name"] = name
            seen["nargs"] = 2
            return "ok"

    manager = MCPManager.__new__(MCPManager)
    result = await manager._invoke(Session(), "search", {"q": "a"}, lambda *_args: None)
    assert result == "ok"
    assert seen == {"name": "search", "nargs": 2}


@pytest.mark.asyncio
async def test_mcp_tool_closes_the_progress_row(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.mcp.tool import MCPTool

    board = McpProgress()
    monkeypatch.setattr("core.mcp.progress.get_mcp_progress", lambda: board)

    class Manager:
        async def call_tool(self, server: str, tool: str, arguments: dict, progress_callback=None):
            progress_callback(2, 4, "halfway")
            return "done"

    tool = MCPTool(
        server_name="docs",
        tool_name="search",
        description="search",
        input_schema={},
        manager=Manager(),  # type: ignore[arg-type]
    )
    text = await tool.execute(q="a")
    assert text == "done"
    run = next(iter(board._runs.values()))
    assert run.running is False
    assert run.message == "halfway"


@pytest.mark.asyncio
async def test_prepare_session_compresses_before_the_new_message(monkeypatch) -> None:
    from core.runtime.session import prepare_session

    seen: dict[str, object] = {}

    async def fake_compress(agent, conversation_id, messages, extra_tokens=0):
        seen["extra"] = extra_tokens
        seen["contents"] = [item.get("content") for item in messages]
        return messages, True

    monkeypatch.setattr("core.runtime.context_session.compress_session_if_needed", fake_compress)

    class Memory:
        async def get_conversation(self, conversation_id: str, limit=None):
            return [{"role": "assistant", "content": "earlier"}]

        async def save_message(self, conversation_id: str, role: str, content: str) -> None:
            return None

    class Counter:
        def count_text_tokens(self, text: str) -> int:
            return len(text)

    agent = type("Agent", (), {})()
    agent.memory = Memory()
    agent.context_manager = type("Ctx", (), {"token_counter": Counter()})()
    messages, compressed = await prepare_session(agent, "hello", "conv")
    assert compressed is True
    assert seen["extra"] == len("hello") + 512
    assert "hello" not in seen["contents"]
    assert messages[-1]["content"] == "hello"
