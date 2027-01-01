"""The agent can see the generation queue and tells the user its size."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from core.presenters.final_content import resolve_messenger_final_content
from core.runtime.agent_tasks import get_agent_task_registry, visible_background_final
from holix_media.config import MediaConfig, MediaProvider
from holix_media.providers import MediaBlob, generate_video
from holix_media.queue import (
    QueueSnapshot,
    clear_seen,
    count_from_job_payload,
    parse_comfy_generations,
    queue_sentence,
)
from holix_media.tools import GenerateVideoTool, GenerationQueueTool


@pytest.fixture(autouse=True)
def _clear_tasks():
    get_agent_task_registry().clear()
    clear_seen()
    yield
    get_agent_task_registry().clear()
    clear_seen()


def test_queue_sentence_and_job_payload() -> None:
    assert queue_sentence(3, english=False) == "Сейчас в очереди на генерацию: 3."
    assert queue_sentence(3, english=True) == "Generation queue now: 3."
    assert count_from_job_payload({"status": "queued", "queue_ahead": 2}) == 3
    assert count_from_job_payload({"status": "queued", "queue_ahead": 0}) == 1
    assert count_from_job_payload({"status": "completed", "queue_ahead": 0}) is None
    assert count_from_job_payload({"status": "failed", "queue_ahead": 4}) is None


def test_parse_comfy_generations_uses_gpu_and_active_rows() -> None:
    parsed = parse_comfy_generations(
        {
            "object": "list",
            "comfy": {"in_flight": 1, "waiting": 2},
            "data": [
                {
                    "id": "video_a",
                    "status": "queued",
                    "model": "minimax-hailuo-02",
                    "queue_ahead": 1,
                    "prompt": "secret prompt",
                },
                {"id": "img_b", "status": "completed", "model": "z", "queue_ahead": 0},
            ],
        }
    )
    assert parsed is not None
    assert parsed.total == 3
    assert parsed.jobs[0]["id"] == "video_a"
    assert "prompt" not in parsed.jobs[0]
    assert parse_comfy_generations({"data": [{"id": "m"}]}) is None


def _video_config() -> MediaConfig:
    return MediaConfig(
        enabled=True,
        auto_send=False,
        output_subdir="media",
        image_providers=(),
        video_providers=(
            MediaProvider(
                id="mikrollm",
                kind="video",
                type="openai_videos",
                base_url="http://127.0.0.1:9/v1",
                api_key_env="",
                model="minimax-hailuo-02",
                extra={"api_key": "test"},
            ),
        ),
    )


@pytest.mark.asyncio
async def test_start_tells_the_provider_queue(monkeypatch, tmp_path: Path) -> None:
    gate = asyncio.Event()

    async def _slow(*_args, on_status=None, **_kwargs):
        if on_status:
            on_status({"id": "video_1", "status": "queued", "queue_ahead": 2})
        await gate.wait()
        return MediaBlob(b"mp4", "video/mp4", "clip.mp4")

    async def _no_remote(_providers):
        return None

    monkeypatch.setattr("holix_media.tools.generate_video", _slow)
    monkeypatch.setattr("holix_media.tools._QUEUE_WAIT_S", 2.0)
    monkeypatch.setattr("holix_media.tools._profile_english", lambda _profile: False)
    monkeypatch.setattr("holix_media.queue.read_provider_queue", _no_remote)
    monkeypatch.setattr(
        "holix_media.tools.save_blob",
        lambda blob, agent=None, subdir="media": tmp_path / "clip.mp4",
    )
    result = await GenerateVideoTool(config=_video_config()).execute(prompt="storm")
    assert "Сейчас в очереди на генерацию: 3." in result
    assert result.startswith("Background task started:")
    gate.set()


@pytest.mark.asyncio
async def test_generation_queue_tool_prefers_the_gpu_list(monkeypatch) -> None:
    async def _gpu(_providers):
        return QueueSnapshot(total=4, running=1, waiting=3, jobs=())

    monkeypatch.setattr("holix_media.queue.read_provider_queue", _gpu)
    monkeypatch.setattr("holix_media.tools._profile_english", lambda _profile: False)
    text = await GenerationQueueTool(config=_video_config()).execute()
    assert text.startswith("Сейчас в очереди на генерацию: 4.")
    assert "source=gpu" in text
    assert "GPU выполняется=1 ожидает=3" in text


def test_empty_reply_keeps_the_queue_sentence() -> None:
    note = (
        "Background task started: id=task_abc — Генерация видео.\n"
        "Сейчас в очереди на генерацию: 3.\n"
        "Когда изображение или видео будет готово, оно придёт в чат."
    )
    assert resolve_messenger_final_content("", last_tool_result=note) == (
        "Сейчас в очереди на генерацию: 3."
    )
    echoed = resolve_messenger_final_content(note)
    assert echoed == "Сейчас в очереди на генерацию: 3."
    told = resolve_messenger_final_content("Запустил генерацию.", last_tool_result=note)
    assert told == "Запустил генерацию.\n\nСейчас в очереди на генерацию: 3."


def test_visible_final_hides_the_start_note_and_keeps_the_count() -> None:
    messages = [
        {"role": "user", "content": "сделай видео"},
        {
            "role": "tool",
            "content": (
                "Background task started: id=task_abc — Генерация видео.\n"
                "Сейчас в очереди на генерацию: 2."
            ),
        },
    ]
    assert (
        visible_background_final(
            "Background task started: id=task_abc — Генерация видео.",
            messages,
        )
        == "Сейчас в очереди на генерацию: 2."
    )
    assert visible_background_final("Генерирую.", messages) == (
        "Генерирую.\n\nСейчас в очереди на генерацию: 2."
    )


@pytest.mark.asyncio
async def test_video_create_reports_queue_ahead_before_polling() -> None:
    class _Http:
        async def post_json(self, *_args, **_kwargs):
            return {"id": "video_9", "status": "queued", "queue_ahead": 4}

        async def get_json(self, *_args, **_kwargs):
            await asyncio.sleep(30)
            return {}

        async def get_bytes(self, *_args, **_kwargs):
            return b"", ""

    seen: list[dict] = []
    provider = _video_config().video_providers[0]
    job = asyncio.create_task(
        generate_video(provider, "shore", http=_Http(), on_status=seen.append)
    )
    for _ in range(50):
        if seen:
            break
        await asyncio.sleep(0.02)
    job.cancel()
    with pytest.raises(asyncio.CancelledError):
        await job
    assert seen and seen[0]["queue_ahead"] == 4
    assert count_from_job_payload(seen[0]) == 5
