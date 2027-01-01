"""Tests for /api/holix/profiles/{id}/skills routes."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def holix_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HOLIX_HOME", str(tmp_path))
    monkeypatch.setenv("HOLIX_ENV", "development")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_skills_list_and_assignments(
    holix_home: Path,
    gateway_client: TestClient,
    gateway_auth_headers: dict,
) -> None:
    from cli.core import ProfileManager

    ProfileManager().create_profile("skills-test")

    listed = gateway_client.get(
        "/api/holix/profiles/skills-test/skills",
        headers=gateway_auth_headers,
    )
    assert listed.status_code == 200
    assert "skills" in listed.json()

    seeded = gateway_client.post(
        "/api/holix/profiles/skills-test/skills/seed-bundled",
        headers=gateway_auth_headers,
    )
    assert seeded.status_code == 200

    patched = gateway_client.patch(
        "/api/holix/profiles/skills-test/skills/assignments",
        headers=gateway_auth_headers,
        json={"assignments": {"main": ["holix-cron"]}},
    )
    assert patched.status_code == 200
    assert patched.json()["reload_required"] is True

    assignments = gateway_client.get(
        "/api/holix/profiles/skills-test/skills/assignments",
        headers=gateway_auth_headers,
    )
    assert assignments.status_code == 200
    assert assignments.json()["assignments"]["main"] == ["holix-cron"]


def test_skill_create_update_delete_and_tier(
    holix_home: Path,
    gateway_client: TestClient,
    gateway_auth_headers: dict,
) -> None:
    from cli.core import ProfileManager

    manager = ProfileManager()
    manager.create_profile("skills-test")
    config = manager.load_profile("skills-test")
    auto = Path(config.skills_dir) / "auto-gold.md"
    auto.parent.mkdir(parents=True, exist_ok=True)
    auto.write_text(
        "---\n"
        "name: auto-gold\n"
        "description: agent note\n"
        "origin: agent\n"
        "quality_score: 74\n"
        "tags: []\n"
        "---\n\n"
        "steps\n",
        encoding="utf-8",
    )

    listed = gateway_client.get(
        "/api/holix/profiles/skills-test/skills?limit=500",
        headers=gateway_auth_headers,
    )
    assert listed.status_code == 200
    row = next(item for item in listed.json()["skills"] if item["name"] == "auto-gold")
    assert row["origin"] == "agent"
    assert row["quality_score"] == 74
    assert row["tier"]["id"] == "gold"
    assert row["tier"]["label"] == "Золото"

    created = gateway_client.post(
        "/api/holix/profiles/skills-test/skills",
        headers=gateway_auth_headers,
        json={
            "name": "Desk Note",
            "description": "A note",
            "content": "# Hello\n",
            "tags": ["desk"],
        },
    )
    assert created.status_code == 200
    body = created.json()
    assert body["name"] == "desk-note"
    assert body["origin"] == "user"
    assert body["tier"]["id"] == "none"
    assert body["content"] == "# Hello"

    again = gateway_client.post(
        "/api/holix/profiles/skills-test/skills",
        headers=gateway_auth_headers,
        json={"name": "desk-note", "description": "dup", "content": "x"},
    )
    assert again.status_code == 409

    patched = gateway_client.patch(
        "/api/holix/profiles/skills-test/skills/desk-note",
        headers=gateway_auth_headers,
        json={"description": "Updated", "content": "body"},
    )
    assert patched.status_code == 200
    assert patched.json()["description"] == "Updated"
    assert patched.json()["content"] == "body"

    removed = gateway_client.delete(
        "/api/holix/profiles/skills-test/skills/desk-note",
        headers=gateway_auth_headers,
    )
    assert removed.status_code == 200
    assert removed.json()["ok"] is True
    missing = gateway_client.get(
        "/api/holix/profiles/skills-test/skills/desk-note",
        headers=gateway_auth_headers,
    )
    assert missing.status_code == 404
