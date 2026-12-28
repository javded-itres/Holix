"""Markdown in the dialogue, and generated images and videos beside it."""

from __future__ import annotations

from types import SimpleNamespace

from core.voice.live import LiveVoiceSession
from core.voice.media_shelf import shelf
from core.voice.speech import plain_speech, split_for_voice


def test_markdown_is_shown_and_spoken_without_markup() -> None:
    display, speech, rest = split_for_voice("- **найди** файл\nещё текст")
    assert display == "- **найди** файл\n"
    assert speech == "найди файл"
    assert rest == "ещё текст"
    assert plain_speech("Смотри [сайт](https://example.com) и `код`.") == "Смотри сайт и код."
    assert plain_speech("![кот](file:///tmp/cat.png)") == "кот"


def test_generated_file_is_shown_only_inside_the_workspace(tmp_path) -> None:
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
        assert image.type == "media" and image.state == "image" and image.tool_name == "cat.png"
        assert video.type == "media" and video.state == "video" and video.tool_name == "clip.mp4"
        assert shelf.get(image.text) == picture.resolve()
        assert shelf.get(video.text) == clip.resolve()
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
