"""Child-process argv for CPython and the Nuitka binary."""

from __future__ import annotations

import pytest
from cli.runtime_exec import RUN_MODULE_FLAG, maybe_dispatch_run_module, module_command


def test_module_command_uses_python_dash_m(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("cli.runtime_exec.is_nuitka_binary", lambda: False)
    monkeypatch.setattr("cli.runtime_exec.sys.executable", "/usr/bin/python3")
    assert module_command("integrations.telegram.main", "--profile", "default") == [
        "/usr/bin/python3",
        "-m",
        "integrations.telegram.main",
        "--profile",
        "default",
    ]


def test_module_command_detects_binary_executable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("cli.runtime_exec.sys.executable", "/opt/holix_launcher.dist/holix")
    assert module_command("integrations.telegram.main")[:3] == [
        "/opt/holix_launcher.dist/holix",
        RUN_MODULE_FLAG,
        "integrations.telegram.main",
    ]


def test_module_command_uses_run_module_in_binary(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("cli.runtime_exec.is_nuitka_binary", lambda: True)
    monkeypatch.setattr("cli.runtime_exec.sys.executable", "/opt/holix")
    assert module_command("cli.services.gateway_worker", "--port", "8000") == [
        "/opt/holix",
        RUN_MODULE_FLAG,
        "cli.services.gateway_worker",
        "--port",
        "8000",
    ]


def test_dispatch_runs_registered_entrypoint(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, list[str]] = {}

    def fake_entry(argv: list[str] | None) -> int:
        seen["argv"] = list(argv or [])
        return 7

    monkeypatch.setattr(
        "cli.runtime_exec._entrypoint",
        lambda module: fake_entry if module == "integrations.telegram.main" else None,
    )
    monkeypatch.setattr("core.platform_compat.ensure_multiprocessing_support", lambda: None)
    with pytest.raises(SystemExit) as exc:
        maybe_dispatch_run_module(
            ["holix", RUN_MODULE_FLAG, "integrations.telegram.main", "--profile", "default"]
        )
    assert exc.value.code == 7
    assert seen["argv"] == ["--profile", "default"]


def test_dispatch_ignores_normal_cli() -> None:
    maybe_dispatch_run_module(["holix", "gateway", "start"])
