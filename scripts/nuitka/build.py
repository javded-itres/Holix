#!/usr/bin/env python3
"""Build the Holix standalone binary, or a Nuitka extension module.

Reads ``[tool.nuitka]`` (host) and ``[tool.holix.nuitka]`` (entry path and
extension modules) from the repository ``pyproject.toml``.

Host binary (Linux, macOS, Windows)::

    uv sync --group nuitka --extra telegram --extra max
    uv run python scripts/nuitka/build.py

Compiled extension module (same Python and Nuitka as the host)::

    uv sync --group nuitka --extra demo
    uv run python scripts/nuitka/build.py --target extension --module holix_extension_demo

``--dry-run`` prints the Nuitka command and does not compile.
"""

from __future__ import annotations

import argparse
import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - project requires Python 3.12
    raise SystemExit(
        "Python 3.12+ is required (tomllib). Run: uv run python scripts/nuitka/build.py"
    ) from None

ROOT = Path(__file__).resolve().parents[2]


def _flags(table: dict[str, Any]) -> list[str]:
    """Turn a ``[tool.nuitka]``-style table into CLI options."""
    flags: list[str] = []
    for key, value in table.items():
        option = "--" + key
        if isinstance(value, bool):
            if value:
                flags.append(option)
            continue
        if isinstance(value, list):
            for item in value:
                flags.append(f"{option}={item}")
            continue
        flags.append(f"{option}={value}")
    return flags


def _load_config() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], str]:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    host = data.get("tool", {}).get("nuitka")
    if not isinstance(host, dict):
        raise SystemExit("pyproject.toml is missing [tool.nuitka]")
    holix = data.get("tool", {}).get("holix", {}).get("nuitka")
    if not isinstance(holix, dict):
        raise SystemExit("pyproject.toml is missing [tool.holix.nuitka]")
    extension = holix.get("extension")
    if not isinstance(extension, dict):
        raise SystemExit("pyproject.toml is missing [tool.holix.nuitka.extension]")
    version = str(data.get("project", {}).get("version") or "0.0.0")
    return host, holix, extension, version


def _windows_version(version: str) -> str | None:
    """Nuitka ``--file-version`` accepts four numeric parts."""
    parts = version.split(".")
    if not parts or any(not part.isdigit() for part in parts):
        return None
    while len(parts) < 4:
        parts.append("0")
    return ".".join(parts[:4])


def _compiler_ready() -> None:
    if sys.platform == "linux":
        missing = [name for name in ("gcc", "patchelf") if shutil.which(name) is None]
        if missing:
            raise SystemExit(
                "missing "
                + " and ".join(missing)
                + ". Install build-essential and patchelf "
                + "(Debian/Ubuntu: sudo apt-get install -y build-essential patchelf)."
            )
        return
    if sys.platform == "darwin":
        if shutil.which("clang") is None and shutil.which("gcc") is None:
            raise SystemExit(
                "missing a C compiler. Install Xcode Command Line Tools: xcode-select --install"
            )
        return
    if sys.platform == "win32" and shutil.which("cl") is None:
        raise SystemExit(
            "missing cl.exe. Run this from a Visual Studio developer prompt, "
            "or install the Desktop development with C++ workload."
        )


def _nuitka_ready() -> None:
    if importlib.util.find_spec("nuitka") is None:
        raise SystemExit(
            "Nuitka is not installed. Run: uv sync --group nuitka --extra telegram --extra max"
        )


def _host_command(host: dict[str, Any], holix: dict[str, Any], version: str) -> list[str]:
    entry_rel = str(holix.get("entry") or "scripts/nuitka/holix_launcher.py")
    entry = ROOT / entry_rel
    if not entry.is_file():
        raise SystemExit(f"Nuitka entry file does not exist: {entry_rel}")
    command = [sys.executable, "-m", "nuitka", *_flags(host), str(entry)]
    if sys.platform == "win32":
        command.append("--windows-console-mode=force")
        file_version = _windows_version(version)
        command.append("--company-name=ITRES")
        command.append("--product-name=Holix")
        command.append(f"--product-version={version}")
        if file_version is not None:
            command.append(f"--file-version={file_version}")
    output_dir = ROOT / str(host.get("output-dir") or "build/nuitka")
    command.append(f"--report={output_dir / 'compilation-report.xml'}")
    return command


def _extension_command(extension: dict[str, Any], module: str) -> list[str]:
    command = [sys.executable, "-m", "nuitka", "--module"]
    as_path = Path(module)
    if as_path.suffix == ".py" or "/" in module or "\\" in module:
        file_path = as_path if as_path.is_file() else ROOT / module
        if not file_path.is_file():
            raise SystemExit(f"extension file does not exist: {module}")
        command.append(str(file_path))
    else:
        command.append(module)
        command.append(f"--include-package={module.split('.')[0]}")
    command.extend(_flags(extension))
    output_dir = ROOT / str(extension.get("output-dir") or "build/nuitka/extensions")
    command.append(f"--report={output_dir / 'compilation-report.xml'}")
    return command


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compile Holix with Nuitka")
    parser.add_argument("--target", choices=("host", "extension"), default="host")
    parser.add_argument(
        "--module",
        help="Extension package, dotted module, or .py file. Required for --target extension.",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print the Nuitka command and exit")
    args, extra = parser.parse_known_args(argv)
    if args.target == "extension" and not args.module:
        parser.error("--module is required when --target extension")
    if extra[:1] == ["--"]:
        extra = extra[1:]

    host, holix, extension, version = _load_config()
    if args.target == "host":
        command = _host_command(host, holix, version)
        output_dir = ROOT / str(host.get("output-dir") or "build/nuitka")
    else:
        command = _extension_command(extension, args.module or "")
        output_dir = ROOT / str(extension.get("output-dir") or "build/nuitka/extensions")
    command.extend(extra)

    print(" ".join(command))
    if args.dry_run:
        return 0

    _nuitka_ready()
    _compiler_ready()
    output_dir.mkdir(parents=True, exist_ok=True)
    completed = subprocess.run(command, cwd=ROOT, check=False)
    if completed.returncode == 0 and args.target == "host":
        entry = Path(str(holix.get("entry") or "scripts/nuitka/holix_launcher.py"))
        print(f"dist: {output_dir / (entry.stem + '.dist')}")
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())
