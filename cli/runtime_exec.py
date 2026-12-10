"""Re-exec Holix modules from a Nuitka binary or from CPython.

CPython uses ``python -m package.module``. A standalone binary is not an
interpreter: ``holix -m ...`` falls through to the CLI. Spawned workers
(gateway, Telegram, MAX, cron, docs) therefore use ``holix --run-module``
when this process is the compiled executable.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

RUN_MODULE_FLAG = "--run-module"


def is_nuitka_binary() -> bool:
    """True when this process is the compiled Holix executable.

    Nuitka injects ``__compiled__`` into the compiled module. The standalone
    binary also reports itself as ``sys.executable`` named ``holix``. CPython's
    ``sys.executable`` stays ``python`` / ``python3``, including ``uv run holix``.
    """
    if "__compiled__" in globals():
        return True
    return Path(sys.executable).name.lower() in {"holix", "holix.exe"}


def module_command(module: str, *args: str) -> list[str]:
    """Argv that runs ``module`` as ``__main__`` in a child process."""
    if is_nuitka_binary():
        return [sys.executable, RUN_MODULE_FLAG, module, *args]
    return [sys.executable, "-m", module, *args]


def _entrypoint(module: str) -> Callable[[list[str] | None], int | None]:
    if module == "cli.services.gateway_worker":
        from cli.services.gateway_worker import main as entry
    elif module == "cli.services.cron_worker":
        from cli.services.cron_worker import main as entry
    elif module == "cli.services.docs_worker":
        from cli.services.docs_worker import main as entry
    elif module == "cli.tui.web_entry":
        from cli.tui.web_entry import main as entry
    elif module == "cli.services.compiled_imports":
        from cli.services.compiled_imports import main as entry
    elif module == "integrations.telegram.main":
        from integrations.telegram.main import cli_main as entry
    elif module == "integrations.max.main":
        from integrations.max.main import cli_main as entry
    else:
        raise SystemExit(f"Unknown Holix module {module!r}")
    return entry


def maybe_dispatch_run_module(argv: list[str] | None = None) -> None:
    """Run a worker module and exit when argv starts with ``--run-module``."""
    args = list(sys.argv if argv is None else argv)
    if len(args) < 3 or args[1] != RUN_MODULE_FLAG:
        return
    from core.platform_compat import ensure_multiprocessing_support

    ensure_multiprocessing_support()
    module = args[2]
    entry = _entrypoint(module)
    code = entry(args[3:])
    raise SystemExit(0 if code is None else code)
