"""Web search settings over the voice socket: DuckDuckGo default, save to profile."""

from __future__ import annotations

import asyncio

import api.routers.voice_live as voice_live
import pytest
from core.search.config import SearchConfig


class _Ws:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send_json(self, payload: dict) -> None:
        self.sent.append(payload)


def _default_config() -> dict:
    return {
        "strategy": "first_success",
        "providers": ["duckduckgo"],
        "duckduckgo": {"enabled": True},
        "searxng": {"enabled": False, "base_url": ""},
        "firecrawl": {"enabled": False},
    }


@pytest.mark.asyncio
async def test_search_get_defaults_to_duckduckgo(monkeypatch) -> None:
    monkeypatch.setattr(
        "core.search.setup_helpers.load_profile_search",
        lambda profile: _default_config(),
    )
    ws = _Ws()

    await voice_live._handle_search(ws, "dialogue", {"op": "get"}, lock=asyncio.Lock())

    msg = ws.sent[-1]
    assert msg["type"] == "search" and msg["op"] == "info"
    assert msg["config"]["providers"] == ["duckduckgo"]
    assert [item["key"] for item in msg["catalog"]] == [
        "duckduckgo",
        "searxng",
        "firecrawl",
    ]


@pytest.mark.asyncio
async def test_search_save_switches_to_searxng(monkeypatch) -> None:
    saved: dict = {}
    applied: dict = {}
    monkeypatch.setattr(
        "core.search.setup_helpers.save_profile_search",
        lambda profile, config: saved.update(profile=profile, config=config),
    )
    monkeypatch.setattr(
        "core.search.engine.set_search_config", lambda config: applied.update(config=config)
    )
    ws = _Ws()

    await voice_live._handle_search(
        ws,
        "dialogue",
        {
            "op": "save",
            "config": {
                "strategy": "first_success",
                "providers": ["searxng"],
                "duckduckgo": {"enabled": False},
                "searxng": {
                    "enabled": True,
                    "base_url": "http://127.0.0.1:8080",
                    "language": "ru",
                },
                "firecrawl": {"enabled": False},
            },
        },
        lock=asyncio.Lock(),
    )

    msg = ws.sent[-1]
    assert msg["op"] == "save" and msg["ok"] is True
    assert saved["profile"] == "dialogue"
    assert saved["config"]["providers"] == ["searxng"]
    assert saved["config"]["searxng"]["base_url"] == "http://127.0.0.1:8080"
    config = applied["config"]
    assert isinstance(config, SearchConfig)
    assert config.enabled_providers() == ["searxng"]


@pytest.mark.asyncio
async def test_search_save_stores_firecrawl_secret_as_env_ref(monkeypatch) -> None:
    saved: dict = {}
    stored: dict = {}
    monkeypatch.setattr(
        "core.search.setup_helpers.save_profile_search",
        lambda profile, config: saved.update(config=config),
    )
    monkeypatch.setattr("core.search.engine.set_search_config", lambda config: None)

    def fake_store(env_var: str, value: str, *, profile: str, store_to_global: bool = True) -> str:
        stored.update(env_var=env_var, value=value, profile=profile)
        return f"${{{env_var}}}"

    monkeypatch.setattr("core.search.setup_helpers.maybe_store_search_secret", fake_store)
    ws = _Ws()

    await voice_live._handle_search(
        ws,
        "dialogue",
        {
            "op": "save",
            "config": {
                "providers": ["firecrawl"],
                "duckduckgo": {"enabled": False},
                "searxng": {"enabled": False},
                "firecrawl": {"enabled": True, "api_key": "fc-secret", "country": "RU"},
            },
        },
        lock=asyncio.Lock(),
    )

    msg = ws.sent[-1]
    assert msg["ok"] is True
    assert stored == {"env_var": "FIRECRAWL_API_KEY", "value": "fc-secret", "profile": "dialogue"}
    assert saved["config"]["firecrawl"]["api_key"] == "${FIRECRAWL_API_KEY}"


@pytest.mark.asyncio
async def test_search_save_requires_a_provider(monkeypatch) -> None:
    monkeypatch.setattr("core.search.setup_helpers.save_profile_search", lambda *a, **k: None)
    monkeypatch.setattr("core.search.engine.set_search_config", lambda *a, **k: None)
    ws = _Ws()

    await voice_live._handle_search(
        ws,
        "dialogue",
        {
            "op": "save",
            "config": {
                "providers": [],
                "duckduckgo": {"enabled": False},
                "searxng": {"enabled": False},
                "firecrawl": {"enabled": False},
            },
        },
        lock=asyncio.Lock(),
    )

    msg = ws.sent[-1]
    assert msg["op"] == "save" and msg["ok"] is False
    assert "поисков" in msg["text"].lower()


@pytest.mark.asyncio
async def test_search_save_requires_searxng_url(monkeypatch) -> None:
    monkeypatch.setattr("core.search.setup_helpers.save_profile_search", lambda *a, **k: None)
    monkeypatch.setattr("core.search.engine.set_search_config", lambda *a, **k: None)
    ws = _Ws()

    await voice_live._handle_search(
        ws,
        "dialogue",
        {
            "op": "save",
            "config": {
                "providers": ["searxng"],
                "duckduckgo": {"enabled": False},
                "searxng": {"enabled": True, "base_url": ""},
                "firecrawl": {"enabled": False},
            },
        },
        lock=asyncio.Lock(),
    )

    msg = ws.sent[-1]
    assert msg["ok"] is False
    assert "searxng" in msg["text"].lower()


@pytest.mark.asyncio
async def test_search_save_refreshes_the_live_agent_engine(monkeypatch) -> None:
    """web_search reads the engine from the live agent, so saving must swap it."""
    from types import SimpleNamespace

    monkeypatch.setattr(
        "core.search.setup_helpers.save_profile_search", lambda profile, config: None
    )
    monkeypatch.setattr("core.search.engine.set_search_config", lambda config: None)
    live = SimpleNamespace(search=object())
    monkeypatch.setattr("core.runtime.agent_sessions.get_agent_session", lambda profile: live)
    ws = _Ws()

    await voice_live._handle_search(
        ws,
        "dialogue",
        {
            "op": "save",
            "config": {
                "providers": ["searxng"],
                "duckduckgo": {"enabled": False},
                "searxng": {"enabled": True, "base_url": "http://127.0.0.1:8080"},
                "firecrawl": {"enabled": False},
            },
        },
        lock=asyncio.Lock(),
    )

    assert ws.sent[-1]["ok"] is True
    from core.search.engine import SearchEngine

    assert isinstance(live.search, SearchEngine)
    assert live.search._config.enabled_providers() == ["searxng"]
