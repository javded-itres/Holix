"""Recap footnote: one sentence, not part of the conversation."""

from __future__ import annotations

import pytest
from core.runtime.session_recap import (
    cached_recap,
    clean_recap_text,
    recap_for_messages,
    recap_transcript,
    store_recap,
)


def test_clean_recap_drops_the_label_and_extra_lines():
    assert clean_recap_text('Recap — "Мы поправили кнопки."') == "Мы поправили кнопки."
    assert clean_recap_text("We fixed\n\nthe parser.") == "We fixed the parser."


def test_transcript_keeps_user_and_assistant_only():
    text = recap_transcript(
        [
            {"role": "user", "content": "Поправь кнопки"},
            {"role": "tool", "content": "diff"},
            {"role": "assistant", "content": "Кнопки больше не наезжают."},
        ]
    )
    assert "Поправь кнопки" in text
    assert "Кнопки больше не наезжают." in text
    assert "diff" not in text


def test_transcript_needs_both_sides():
    assert recap_transcript([{"role": "user", "content": "Привет"}]) == ""


@pytest.mark.asyncio
async def test_cache_skips_the_model(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "core.runtime.session_recap._path",
        lambda profile: tmp_path / "session_recaps.json",
    )
    messages = [
        {"role": "user", "content": "Скрой меню"},
        {"role": "assistant", "content": "Кнопка стоит отдельно от текста."},
    ]
    transcript = recap_transcript(messages)
    store_recap("dialogue", "chat-1", "Мы развели кнопку и текст.", transcript)
    calls = {"n": 0}

    async def boom(*_args, **_kwargs):
        calls["n"] += 1
        return "unused"

    monkeypatch.setattr("core.llm.side_model.complete_small", boom)
    text = await recap_for_messages(
        object(), "model", messages, profile="dialogue", conversation_id="chat-1"
    )
    assert text == "Мы развели кнопку и текст."
    assert calls["n"] == 0
    assert cached_recap("dialogue", "chat-1", transcript) == text
