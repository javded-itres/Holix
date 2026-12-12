"""Dialogue voice is stored on the profile."""

from __future__ import annotations

import pytest
from core.voice.profile_settings import dialogue_settings, normalize_voice, save_dialogue_settings


def test_put_settings_saves_the_chat_column(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    from api.deps import verify_api_key
    from api.routers.voice_live import router
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    monkeypatch.setenv("HOLIX_HOME", str(tmp_path))
    put = next(
        route
        for route in router.routes
        if getattr(route, "path", "") == "/v1/voice/settings"
        and "PUT" in getattr(route, "methods", ())
    )
    assert put.endpoint.__name__ == "write_voice_settings"
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[verify_api_key] = lambda: {
        "permissions": ["read", "write"],
        "id": 1,
    }
    response = TestClient(app).put(
        "/v1/voice/settings",
        json={"voice": "eugene", "show_chat": False},
    )
    assert response.status_code == 200
    assert response.json()["show_chat"] is False
    again = TestClient(app).get("/v1/voice/settings")
    assert again.status_code == 200
    assert again.json()["show_chat"] is False


def test_known_voices_and_aliases() -> None:
    assert normalize_voice("Aidar") == "aidar"
    assert normalize_voice("alloy") == "xenia"
    assert normalize_voice("onyx") == "eugene"
    assert normalize_voice("robot") == ""


def test_voice_and_chat_visibility_roundtrip(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setenv("HOLIX_HOME", str(tmp_path))
    first = dialogue_settings("default")
    assert first["voice"] in {"xenia", "baya", "kseniya", "aidar", "eugene"}
    assert first["show_chat"] is False
    saved = save_dialogue_settings("default", voice="aidar", show_chat=False)
    assert saved["voice"] == "aidar"
    assert saved["show_chat"] is False
    again = dialogue_settings("default")
    assert again["voice"] == "aidar"
    assert again["show_chat"] is False
    aliased = save_dialogue_settings("default", voice="echo")
    assert aliased["voice"] == "aidar"
    with pytest.raises(ValueError):
        save_dialogue_settings("default", voice="robot")
    keyed = save_dialogue_settings("default", api_key="hx_test")
    assert keyed["api_key"] == "hx_test"
    kept = save_dialogue_settings("default", voice="baya")
    assert kept["api_key"] == "hx_test"
    assert kept["voice"] == "baya"
    path = tmp_path / "profiles" / "default" / "extension_settings" / "voice_ui.yaml"
    assert path.is_file()
    stored = path.read_text(encoding="utf-8")
    assert "baya" in stored
    assert "hx_test" in stored


def test_model_must_already_be_on_the_agent(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setenv("HOLIX_HOME", str(tmp_path))
    profile = tmp_path / "profiles" / "default"
    profile.mkdir(parents=True)
    (profile / "config.yaml").write_text(
        "\n".join(
            [
                "model: auto",
                "default_provider: local",
                "providers:",
                "  local:",
                "    base_url: http://127.0.0.1:4000/v1",
                "    api_key: dummy",
                "    default_model: auto",
                "    available_models:",
                "      - auto",
                "      - glm-5.3-flash",
                "agent_models:",
                "  main:",
                "    provider: local",
                "    model: auto",
            ]
        ),
        encoding="utf-8",
    )
    listed = dialogue_settings("default")
    assert listed["model"] == "auto"
    assert [item["id"] for item in listed["models"]] == ["auto", "glm-5.3-flash"]
    saved = save_dialogue_settings("default", model="glm-5.3-flash")
    assert saved["model"] == "glm-5.3-flash"
    assert dialogue_settings("default")["model"] == "glm-5.3-flash"
    with pytest.raises(ValueError):
        save_dialogue_settings("default", model="missing-model")
    assert dialogue_settings("default")["model"] == "glm-5.3-flash"
