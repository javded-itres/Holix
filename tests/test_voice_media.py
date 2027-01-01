"""Markdown in the dialogue, and generated images and videos beside it."""

from __future__ import annotations

from types import SimpleNamespace

from core.voice.live import LiveVoiceSession
from core.voice.media_shelf import shelf
from core.voice.speech import plain_speech, split_for_voice


def test_failed_background_task_wakes_the_dialogue(tmp_path) -> None:
    from core.voice.live import _task_failed, _task_needs_agent, _task_status_line

    assert _task_failed("failed", 254, "Error opening input")
    assert _task_failed("completed", 0, "Traceback (most recent call last):\nTypeError")
    assert not _task_failed("completed", 0, "frames written")
    assert not _task_failed("killed", -1, "stopped")
    line = _task_status_line(
        "Рендер выстрела",
        status="failed",
        code=254,
        output="Error opening input file /tmp/shoot4/frame_%04d.png.",
        failed=True,
    )
    assert line.startswith("Задача упала: Рендер выстрела (код 254).")
    assert "frame_" in line
    assert _task_needs_agent(status="failed", code=254, output="Error opening", failed=True)
    assert not _task_needs_agent(status="killed", code=-1, output="stopped", failed=False)
    assert _task_needs_agent(status="completed", code=0, output="2 passed", failed=False)
    picture = tmp_path / "frame.png"
    picture.write_bytes(b"\x89PNG\r\n\x1a\n")
    assert _task_needs_agent(
        status="completed",
        code=0,
        output=f"Saved image: {picture}",
        failed=False,
    )


def test_finished_task_is_queued_until_the_turn_ends() -> None:
    agent = SimpleNamespace(config=SimpleNamespace(workspace_root=""))
    hooks = SimpleNamespace(_agent=agent, _profile="default", confirm_tools=False)
    session = LiveVoiceSession(hooks, conversation_id="voice-default")
    sent: list[tuple[str, bool]] = []

    def _capture(
        text: str, mode: str = "", shown: str = "", *, run_agent: str = "", echo: bool = True
    ) -> None:
        sent.append((text, echo))

    session.submit_text = _capture  # type: ignore[method-assign]
    task = SimpleNamespace(
        profile="default",
        conversation_id="voice-default",
        task_id="task_fail",
        description="Рендер выстрела",
        status="failed",
        exit_code=254,
        command="ffmpeg -i /tmp/shoot4/frame_%04d.png",
        output="Error opening input files: No such file or directory",
    )
    try:
        session._turn = SimpleNamespace(done=lambda: False)  # type: ignore[assignment]
        session._report_finished_task(task)
        note = session._events.get_nowait()
        assert note.type == "trace" and note.text.startswith("Задача упала:")
        assert sent == []
        assert session._task_reports and "failed (exit 254)" in session._task_reports[0][0]
        session._report_finished_task(task)
        assert len(session._task_reports) == 1
    finally:
        session._turn = None
        session.close()
        shelf.clear()


def test_idle_failure_starts_a_turn_without_a_user_bubble() -> None:
    agent = SimpleNamespace(config=SimpleNamespace(workspace_root=""))
    hooks = SimpleNamespace(_agent=agent, _profile="default", confirm_tools=False)
    session = LiveVoiceSession(hooks, conversation_id="voice-default")
    sent: list[tuple[str, bool]] = []

    def _capture(
        text: str,
        mode: str = "",
        shown: str = "",
        *,
        run_agent: str = "",
        echo: bool = True,
    ) -> None:
        sent.append((text, echo))

    session.submit_text = _capture  # type: ignore[method-assign]
    task = SimpleNamespace(
        profile="default",
        conversation_id="voice-default",
        task_id="task_fail",
        description="Рендер выстрела",
        status="failed",
        exit_code=254,
        command="ffmpeg -i /tmp/shoot4/frame_%04d.png",
        output="Error opening input files: No such file or directory",
    )
    try:
        session._report_finished_task(task)
        assert sent and sent[0][1] is False and "failed (exit 254)" in sent[0][0]
        assert session._events.get_nowait().type == "trace"
    finally:
        session.close()
        shelf.clear()


def test_finished_image_wakes_the_dialogue_to_continue(tmp_path) -> None:
    picture = tmp_path / "ferrari.png"
    picture.write_bytes(b"\x89PNG\r\n\x1a\n")
    agent = SimpleNamespace(config=SimpleNamespace(workspace_root=str(tmp_path)))
    hooks = SimpleNamespace(_agent=agent, _profile="default", confirm_tools=False)
    session = LiveVoiceSession(hooks, conversation_id="voice-default")
    sent: list[tuple[str, bool]] = []

    def _capture(
        text: str, mode: str = "", shown: str = "", *, run_agent: str = "", echo: bool = True
    ) -> None:
        sent.append((text, echo))

    session.submit_text = _capture  # type: ignore[method-assign]
    task = SimpleNamespace(
        profile="default",
        conversation_id="voice-default",
        task_id="task_pic",
        description="Генерация изображения",
        status="completed",
        exit_code=0,
        command="Ferrari",
        output=f"Saved image: {picture}",
    )
    try:
        session._report_finished_task(task)
        assert sent and sent[0][1] is False
        assert "already in the chat" in sent[0][0]
        assert "Do not call generate_image" in sent[0][0]
        assert "Continue whatever the user still asked for" in sent[0][0]
    finally:
        session.close()
        shelf.clear()


def test_reconnect_reports_a_recent_failure(monkeypatch) -> None:
    import asyncio
    import time

    from core.voice import live as live_mod

    task = SimpleNamespace(
        profile="default",
        conversation_id="voice-default",
        task_id="task_recent",
        description="Рендер выстрела",
        status="failed",
        exit_code=254,
        command="ffmpeg -i /tmp/shoot4/frame_%04d.png",
        output="Error opening input files: No such file or directory",
        finished_at=time.time() - 30,
        started_at=time.time() - 40,
    )
    monkeypatch.setattr(live_mod, "_chat_tasks", lambda profile, conversation_id: [task])
    live_mod._announced_task_ids.discard("task_recent")

    async def _open() -> list[tuple[str, bool]]:
        agent = SimpleNamespace(config=SimpleNamespace(workspace_root=""))
        hooks = SimpleNamespace(_agent=agent, _profile="default", confirm_tools=False)
        session = LiveVoiceSession(hooks, conversation_id="voice-default")
        sent: list[tuple[str, bool]] = []

        def _capture(
            text: str,
            mode: str = "",
            shown: str = "",
            *,
            run_agent: str = "",
            echo: bool = True,
        ) -> None:
            sent.append((text, echo))

        session.submit_text = _capture  # type: ignore[method-assign]
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        session.close()
        return sent

    try:
        sent = asyncio.run(_open())
        assert sent and sent[0][1] is False and "failed (exit 254)" in sent[0][0]
        assert "task_recent" in live_mod._announced_task_ids
    finally:
        live_mod._announced_task_ids.discard("task_recent")
        shelf.clear()


def test_markdown_is_shown_and_spoken_without_markup() -> None:
    display, speech, rest = split_for_voice("- **найди** файл\nещё текст")
    assert display == "- **найди** файл\n"
    assert speech == "найди файл"
    assert rest == "ещё текст"
    assert plain_speech("Смотри [сайт](https://example.com) и `код`.") == "Смотри сайт и код."
    assert plain_speech("![кот](file:///tmp/cat.png)") == "кот"


def test_generated_file_is_shown_from_any_directory(tmp_path) -> None:
    picture = tmp_path / "Holix Dialogue" / "cat.png"
    picture.parent.mkdir()
    picture.write_bytes(b"\x89PNG\r\n\x1a\n")
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"\x00\x00\x00\x18ftyp")
    outside = tmp_path.parent / "voice-media-outside.png"
    outside.write_bytes(b"\x89PNG\r\n\x1a\n")
    notes = tmp_path / "notes.txt"
    notes.write_text("secret", encoding="utf-8")
    agent = SimpleNamespace(config=SimpleNamespace(workspace_root=str(tmp_path)))
    hooks = SimpleNamespace(_agent=agent, _profile="default", confirm_tools=False)
    session = LiveVoiceSession(hooks, conversation_id="voice-default")
    try:
        session._show_task_media(
            SimpleNamespace(
                profile="default",
                conversation_id="voice-default",
                output=(
                    f"Saved image: {picture}\n"
                    f"Saved video: {clip}\n"
                    f"Saved image: {outside}\n"
                    f"Saved image: {notes}"
                ),
            )
        )
        image = session._events.get_nowait()
        video = session._events.get_nowait()
        outside_image = session._events.get_nowait()
        assert image.type == "media" and image.state == "image" and image.tool_name == "cat.png"
        assert video.type == "media" and video.state == "video" and video.tool_name == "clip.mp4"
        assert outside_image.type == "media" and outside_image.state == "image"
        assert outside_image.tool_name == "voice-media-outside.png"
        assert shelf.get(image.text) == picture.resolve()
        assert shelf.get(video.text) == clip.resolve()
        assert shelf.get(outside_image.text) == outside.resolve()
        assert session._events.empty()
        session._show_task_media(
            SimpleNamespace(
                profile="other",
                conversation_id="voice-default",
                output=f"Saved image: {picture}",
            )
        )
        assert session._events.empty()
    finally:
        session.close()
        shelf.clear()
        outside.unlink(missing_ok=True)


def test_tool_result_shows_a_render_from_outside_the_workspace(tmp_path, monkeypatch) -> None:
    from core.agent_events import FinalResponseEvent, ToolCallResultEvent

    render = tmp_path.parent / "voice-media-render.png"
    render.write_bytes(b"\x89PNG\r\n\x1a\n")
    relative = tmp_path / "Holix Dialogue" / "cat.png"
    relative.parent.mkdir()
    relative.write_bytes(b"\x89PNG\r\n\x1a\n")
    agent = SimpleNamespace(config=SimpleNamespace(workspace_root=str(tmp_path)))
    hooks = SimpleNamespace(_agent=agent, _profile="default", confirm_tools=False)
    session = LiveVoiceSession(hooks, conversation_id="voice-default")
    try:
        session._show_result_media(
            ToolCallResultEvent(
                tool_name="mcp_blender_execute_blender_code",
                result=f"Code executed successfully: {render} True 347697",
                conversation_id="voice-default",
            )
        )
        shown = session._events.get_nowait()
        assert shown.type == "media" and shown.state == "image"
        assert shown.tool_name == "voice-media-render.png"
        assert shelf.get(shown.text) == render.resolve()

        session._show_result_media(
            ToolCallResultEvent(
                tool_name="mcp_blender_execute_blender_code",
                result=f"Code executed successfully: {render} True 347697",
                conversation_id="voice-other",
            )
        )
        session._show_result_media(
            FinalResponseEvent(
                content=(
                    f"Рендер: {render}\n"
                    "и ещё https://example.com/cat.png\n"
                    "Saved image: Holix Dialogue/cat.png"
                ),
                conversation_id="voice-default",
            )
        )
        again = session._events.get_nowait()
        assert again.tool_name == "cat.png"
        assert shelf.get(again.text) == relative.resolve()
        assert session._events.empty()

        monkeypatch.chdir(tmp_path)
        assert shelf.publish(relative.relative_to(tmp_path)) is None
    finally:
        session.close()
        shelf.clear()
        render.unlink(missing_ok=True)


def test_pytest_does_not_write_the_home_shelf(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("HOLIX_HOME", str(tmp_path))
    picture = tmp_path / "a.png"
    picture.write_bytes(b"\x89PNG\r\n\x1a\n")
    try:
        published = shelf.publish(picture)
        assert published is not None
        assert shelf.get(published[0]) == picture.resolve()
        assert not (tmp_path / "data" / "media_shelf.json").exists()
    finally:
        shelf.clear()


def test_shelf_keeps_a_token_after_a_new_process(tmp_path) -> None:
    from core.voice.media_shelf import MediaShelf

    picture = tmp_path / "ferrari.png"
    picture.write_bytes(b"\x89PNG\r\n\x1a\n")
    store = tmp_path / "data" / "media_shelf.json"
    first = MediaShelf(store=store, remember=True)
    published = first.publish(picture)
    assert published is not None
    token, kind = published
    assert kind == "image"
    gone = tmp_path / "missing.png"
    gone.write_bytes(b"\x89PNG\r\n\x1a\n")
    dropped = first.publish(gone)
    assert dropped is not None
    gone.unlink()
    second = MediaShelf(store=store, remember=True)
    assert second.get(token) == picture.resolve()
    assert second.get(dropped[0]) is None
    second.clear()
    assert not MediaShelf(store=store, remember=True).get(token)


def test_profile_library_lists_saved_media_newest_first(tmp_path, monkeypatch) -> None:
    import json
    import os
    import time

    from core.voice.media_shelf import profile_library

    monkeypatch.setenv("HOLIX_HOME", str(tmp_path))
    work = tmp_path / "work"
    media = work / "media"
    media.mkdir(parents=True)
    old = media / "old.png"
    new = media / "new.png"
    old.write_bytes(b"\x89PNG\r\n\x1a\n")
    new.write_bytes(b"\x89PNG\r\n\x1a\n")
    (media / "girl.blend").write_text("blend", encoding="utf-8")
    (media / "note.txt").write_text("no", encoding="utf-8")
    now = time.time()
    os.utime(old, (now - 50, now - 50))
    os.utime(new, (now, now))
    pinned = tmp_path / "pinned" / "media"
    pinned.mkdir(parents=True)
    clip = pinned / "clip.mp4"
    clip.write_bytes(b"\x00\x00\x00\x18ftyp")
    os.utime(clip, (now - 10, now - 10))
    profile = tmp_path / "profiles" / "dialogue"
    profile.mkdir(parents=True)
    (profile / "config.yaml").write_text(
        "workspace_root: " + json.dumps(str(work)) + "\n",
        encoding="utf-8",
    )
    data = profile / "data"
    data.mkdir()
    (data / "sdd_active.json").write_text(
        json.dumps(
            {"sessions": {"voice-1": {"project_root": str(tmp_path / "pinned"), "worktree": ""}}}
        ),
        encoding="utf-8",
    )
    try:
        shelf.clear()
        items = profile_library("dialogue")
        assert [item["name"] for item in items] == ["new.png", "clip.mp4", "old.png"]
        assert items[0]["kind"] == "image"
        assert items[1]["kind"] == "video"
        assert shelf.get(items[0]["token"]) == new.resolve()
        assert shelf.get(items[1]["token"]) == clip.resolve()
    finally:
        shelf.clear()
