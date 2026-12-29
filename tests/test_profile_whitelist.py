"""Tests for profile terminal whitelist CLI helpers."""

from __future__ import annotations

from pathlib import Path

import pytest
from core.env_loader import profile_env_path
from core.terminal_whitelist_config import (
    DANGEROUS_PATTERNS_KEY,
    WHITELIST_ENABLED_KEY,
    WHITELIST_EXTRA_KEY,
    add_whitelist_commands,
    parse_command_list,
    read_dangerous_patterns_enabled,
    read_whitelist_enabled,
    read_whitelist_extra,
    remove_whitelist_commands,
    set_dangerous_patterns_enabled,
    set_whitelist_enabled,
)


@pytest.fixture
def profile_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    profile = "dev"
    profiles_root = tmp_path / "profiles"
    profile_dir = profiles_root / profile
    profile_dir.mkdir(parents=True)
    (profile_dir / ".env").write_text("# test profile env\n", encoding="utf-8")
    monkeypatch.setattr("cli.core.PROFILES_DIR", profiles_root)
    monkeypatch.setenv("HOLIX_HOME", str(tmp_path))
    return profile


def test_parse_command_list_dedupes_and_normalizes() -> None:
    assert parse_command_list(" Docker, make ,docker, GIT ") == ["docker", "make", "git"]


def test_add_whitelist_commands_persists_to_profile_env(profile_env: str) -> None:
    added = add_whitelist_commands(profile_env, "ls, cat, python, git")
    assert added == ["ls", "cat", "python", "git"]
    assert read_whitelist_extra(profile_env) == ["ls", "cat", "python", "git"]

    added_again = add_whitelist_commands(profile_env, "docker, ls")
    assert added_again == ["docker"]
    assert read_whitelist_extra(profile_env) == ["ls", "cat", "python", "git", "docker"]

    path = profile_env_path(profile_env)
    text = path.read_text(encoding="utf-8")
    assert f"{WHITELIST_EXTRA_KEY}=ls,cat,python,git,docker" in text


def test_remove_whitelist_commands_updates_profile_env(profile_env: str) -> None:
    add_whitelist_commands(profile_env, "ls, cat, python, git")
    removed = remove_whitelist_commands(profile_env, "cat, missing, python")
    assert removed == ["cat", "python"]
    assert read_whitelist_extra(profile_env) == ["ls", "git"]

    removed_all = remove_whitelist_commands(profile_env, "ls, git")
    assert removed_all == ["ls", "git"]
    assert read_whitelist_extra(profile_env) == []
    path = profile_env_path(profile_env)
    assert WHITELIST_EXTRA_KEY not in path.read_text(encoding="utf-8")


def test_set_whitelist_enabled_writes_profile_env(profile_env: str) -> None:
    set_whitelist_enabled(profile_env, True)
    assert read_whitelist_enabled(profile_env) is True
    path = profile_env_path(profile_env)
    assert f"{WHITELIST_ENABLED_KEY}=true" in path.read_text(encoding="utf-8")

    set_whitelist_enabled(profile_env, False)
    assert read_whitelist_enabled(profile_env) is False
    assert f"{WHITELIST_ENABLED_KEY}=false" in path.read_text(encoding="utf-8")


def test_set_dangerous_patterns_enabled_writes_profile_env(profile_env: str) -> None:
    set_dangerous_patterns_enabled(profile_env, False)
    assert read_dangerous_patterns_enabled(profile_env) is False
    path = profile_env_path(profile_env)
    assert f"{DANGEROUS_PATTERNS_KEY}=false" in path.read_text(encoding="utf-8")

    set_dangerous_patterns_enabled(profile_env, True)
    assert read_dangerous_patterns_enabled(profile_env) is True
    assert f"{DANGEROUS_PATTERNS_KEY}=true" in path.read_text(encoding="utf-8")


def test_dangerous_patterns_toggle_prefers_profile_over_process_env(
    profile_env: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    import core.tools.terminal as terminal_mod

    monkeypatch.setenv("HOLIX_PROFILE", profile_env)
    monkeypatch.setenv("HOLIX_TERMINAL_DANGEROUS_PATTERNS", "true")
    monkeypatch.setenv("TERMINAL_DANGEROUS_PATTERNS", "true")
    set_dangerous_patterns_enabled(profile_env, False)
    assert terminal_mod.dangerous_patterns_enabled() is False
    assert os.environ.get(DANGEROUS_PATTERNS_KEY) == "false"


def test_terminal_whitelist_enabled_prefers_profile_over_process_env(
    profile_env: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Studio systemd often injects WHITELIST=true; Settings UI writes profile false."""
    import os
    from importlib import reload

    import core.tools.terminal as terminal_mod

    monkeypatch.setenv("HOLIX_PROFILE", profile_env)
    monkeypatch.setenv("HOLIX_TERMINAL_COMMAND_WHITELIST", "true")
    monkeypatch.setenv("TERMINAL_COMMAND_WHITELIST", "true")
    set_whitelist_enabled(profile_env, False)
    reload(terminal_mod)
    assert terminal_mod.terminal_whitelist_enabled() is False
    # Live os.environ also updated by set_whitelist_enabled
    assert os.environ.get("HOLIX_TERMINAL_COMMAND_WHITELIST") == "false"


def test_settings_read_holix_whitelist_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOLIX_TERMINAL_COMMAND_WHITELIST", "false")
    monkeypatch.setenv("HOLIX_TERMINAL_WHITELIST_EXTRA", "docker,make")
    from importlib import reload

    import config

    reload(config)
    assert config.settings.terminal_command_whitelist is False
    assert config.settings.terminal_whitelist_extra == "docker,make"

    monkeypatch.delenv("HOLIX_TERMINAL_COMMAND_WHITELIST", raising=False)
    monkeypatch.delenv("HOLIX_TERMINAL_WHITELIST_EXTRA", raising=False)
    reload(config)
    import core.tools.terminal as terminal_mod

    reload(terminal_mod)
