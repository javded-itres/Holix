import asyncio
import os
import shlex

from config import settings
from core.platform_compat import IS_WINDOWS, subprocess_shell_kwargs
from core.runtime.introspect_signals import (
    INTROSPECT_REFUSAL,
    is_introspect_command,
)
from core.runtime.service_detect import (
    is_long_oneshot_job,
    is_untracked_long_running_command,
    listen_ports_for_pid_tree,
    service_watch_after,
    service_watch_interval,
)
from core.security.safety import command_needs_shell, command_whitelist
from core.security.workspace_command_guard import (
    references_holix_profiles,
    validate_workspace_command,
)
from core.tools.base import BaseTool
from core.workspace import sanitize_paths_in_text

# Re-exports so supervisor / tests keep importing from this module.
_is_untracked_long_running_command = is_untracked_long_running_command


class PromoteForegroundService(Exception):
    """Foreground command is a listening service — move it to the registry."""

    def __init__(self, ports: list[int]):
        self.ports = list(ports)
        super().__init__(f"foreground service on ports {self.ports}")


class ForegroundToBackground(Exception):
    """The foreground wait ended; the process and its communicate task keep running."""

    def __init__(self, process: asyncio.subprocess.Process, comm: asyncio.Task) -> None:
        self.process = process
        self.comm = comm
        super().__init__("foreground timeout")


def raw_ssh_redirect(command: str) -> str | None:
    """Point raw ssh/scp/sftp at ssh_exec instead of the local shell."""
    try:
        argv = shlex.split(command or "", posix=not IS_WINDOWS)
    except ValueError:
        return None
    if not argv:
        return None
    token = argv[0].replace("\\", "/").rsplit("/", 1)[-1].lower()
    if token.endswith(".exe"):
        token = token[:-4]
    if token not in {"ssh", "scp", "sftp"}:
        return None
    return (
        "Error: Do not run ssh, scp, or sftp in the local shell. "
        "Use ssh_exec(host=..., command=..., stdin=...) so the host and the "
        "remote command stay separate arguments. On the first remote step, "
        "load the skill holix-ssh with skill_view. Do not retry with ssh -v."
    )


def _env_bool(raw: str | None, *, default: bool) -> bool:
    if raw is None or not str(raw).strip():
        return default
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


def _runtime_whitelist_profile() -> str:
    """Profile whose ``.env`` owns the terminal allowlist.

    Studio SaaS: the serve process ``HOLIX_PROFILE`` is often ``saas`` while the
    chat run is bound to the user's Holix profile via ContextVar. Prefer the
    execution-context name so Settings toggles match ``run_terminal_command``.
    """
    try:
        from core.tools.execution_context import (
            get_conversation_id,
            get_profile_name,
            profile_scope_depth,
        )

        scoped = (get_profile_name() or "").strip()
        conv = (get_conversation_id() or "").strip()
        in_run = bool(conv and conv != "default")
        # The context default is the name "default" even when nobody selected
        # that profile. A live chat must follow HOLIX_PROFILE, not that sentinel.
        if profile_scope_depth() > 0 and scoped and (in_run or scoped != "default"):
            return scoped
    except Exception:
        pass
    try:
        from core.env_loader import active_profile_name

        return active_profile_name()
    except Exception:
        return "default"


def terminal_whitelist_enabled() -> bool:
    """Whether the terminal allowlist is enforced.

    Priority:
    1. Profile ``.env`` (Settings UI / ``profile whitelist``) — wins over systemd
       EnvironmentFile. Studio often sets ``HOLIX_TERMINAL_COMMAND_WHITELIST`` in
       ``/etc/holix/studio.env`` at process start; those keys are shell-locked and
       would otherwise ignore profile toggles until restart.
    2. Process environment (if profile file has no key).
    3. Settings singleton default.
    """
    try:
        from core.env_loader import read_profile_env_map
        from core.terminal_whitelist_config import (
            WHITELIST_ENABLED_KEY,
            WHITELIST_ENABLED_LEGACY_KEY,
            read_whitelist_enabled,
        )

        profile = _runtime_whitelist_profile()
        env_map = read_profile_env_map(profile)
        if WHITELIST_ENABLED_KEY in env_map or WHITELIST_ENABLED_LEGACY_KEY in env_map:
            return read_whitelist_enabled(profile)
    except Exception:
        pass
    for key in ("HOLIX_TERMINAL_COMMAND_WHITELIST", "TERMINAL_COMMAND_WHITELIST"):
        if key in os.environ:
            return _env_bool(os.environ.get(key), default=True)
    return bool(settings.terminal_command_whitelist)


def dangerous_patterns_enabled() -> bool:
    """Whether destructive-pattern blocking is enforced.

    Independent of the allowlist: with ``HOLIX_TERMINAL_COMMAND_WHITELIST=false``
    the patterns still apply unless this is false. Priority mirrors
    :func:`terminal_whitelist_enabled` — profile ``.env``, then process env,
    then the settings singleton.
    """
    try:
        from core.env_loader import read_profile_env_map
        from core.terminal_whitelist_config import (
            DANGEROUS_PATTERNS_KEY,
            DANGEROUS_PATTERNS_LEGACY_KEY,
            read_dangerous_patterns_enabled,
        )

        profile = _runtime_whitelist_profile()
        env_map = read_profile_env_map(profile)
        if DANGEROUS_PATTERNS_KEY in env_map or DANGEROUS_PATTERNS_LEGACY_KEY in env_map:
            return read_dangerous_patterns_enabled(profile)
    except Exception:
        pass
    for key in ("HOLIX_TERMINAL_DANGEROUS_PATTERNS", "TERMINAL_DANGEROUS_PATTERNS"):
        if key in os.environ:
            return _env_bool(os.environ.get(key), default=True)
    # Older Settings objects loaded before this field existed must not crash
    # the terminal tool. The guard stays on unless it is turned off explicitly.
    return bool(getattr(settings, "terminal_dangerous_patterns", True))


def terminal_whitelist_extra() -> str:
    """Extra allowlist prefixes — profile file first (same reason as enabled)."""
    try:
        from core.env_loader import read_profile_env_map
        from core.terminal_whitelist_config import (
            WHITELIST_EXTRA_KEY,
            WHITELIST_EXTRA_LEGACY_KEY,
            format_command_list,
            read_whitelist_extra,
        )

        profile = _runtime_whitelist_profile()
        env_map = read_profile_env_map(profile)
        if WHITELIST_EXTRA_KEY in env_map or WHITELIST_EXTRA_LEGACY_KEY in env_map:
            return format_command_list(read_whitelist_extra(profile))
    except Exception:
        pass
    for key in ("HOLIX_TERMINAL_WHITELIST_EXTRA", "TERMINAL_WHITELIST_EXTRA"):
        if key in os.environ and str(os.environ.get(key) or "").strip():
            return str(os.environ.get(key) or "")
    return str(settings.terminal_whitelist_extra or "")


def _blocked_sensitive_path_access(
    command: str,
    *,
    jail_enabled: bool,
    workspace_root: str | None = None,
) -> tuple[bool, str]:
    """Block shell commands that reach Holix profile secrets or runtime caches.

    The profile **workspace** is always allowed when ``workspace_root`` is known
    (jail on or off). Without that exception, jail-off admin profiles could not
    ``mv``/``cp`` into ``.../profiles/<name>/workspace`` because the path still
    matches the Holix profiles tree — while secrets (``.env``, other profiles)
    stay blocked either way.

    ``jail_enabled`` is kept for call-site clarity; allowlisting uses
    ``workspace_root`` only.
    """
    del jail_enabled  # secrets guard is independent of jail; see allow_under
    normalized = command.replace("\\", "/").lower()
    # Always allow the configured workspace, even when jail is disabled.
    allow_under = workspace_root if workspace_root else None
    if references_holix_profiles(command, allow_under=allow_under):
        ws_hint = f" Own workspace is allowed: `{workspace_root}`." if workspace_root else ""
        return (
            True,
            "Access to Holix profile directories and secrets is not allowed "
            f"(`.env`, other profiles, profile data — not the workspace).{ws_hint}",
        )
    if (
        ".holix/memory-cache" in normalized
        or "/memory-cache/" in normalized
        or ".runtime-cache" in normalized
        or "/.runtime-cache/" in normalized
    ):
        return True, "Direct access to decrypted memory cache is not allowed."
    return False, ""


def _format_access_denial(*, returncode: int, output: str, error: str) -> str | None:
    """Human-readable explanation for common permission / policy failures."""
    blob = f"{output or ''}\n{error or ''}".lower()
    if not blob.strip() and returncode == 0:
        return None

    # sudo / root
    if (
        "i'm afraid i can't do that" in blob
        or "a password is required" in blob
        or "sudo: " in blob
        and ("not allowed" in blob or "password" in blob or "sorry" in blob)
        or "must be run as root" in blob
        or "operation not permitted" in blob
        or "permission denied" in blob
    ):
        return (
            f"Error (exit code {returncode}): **нет прав доступа**.\n"
            "Команда отклонена ОС (часто: `sudo` недоступен пользователю `holix`, "
            "нет root, или нет прав на файл/каталог).\n"
            "Что делать:\n"
            "- **не** пытаться через sudo от имени holix — это ожидаемо запрещено;\n"
            "- выполнять только в workspace профиля / то, что разрешено jail;\n"
            "- для systemctl/kill чужих процессов нужен root **вне** агента "
            "(ops/SSH), либо отдельный unit, которым holix уже владеет;\n"
            "- переформулировать задачу без привилегий (остановить *свой* "
            "background process через stop_background_process).\n"
            f"STDOUT:\n{output or '(пусто)'}\nSTDERR:\n{error or '(пусто)'}"
        )
    if "access denied" in blob or "authentication failed" in blob:
        return (
            f"Error (exit code {returncode}): **доступ запрещён** (auth/ACL).\n"
            "Проверьте токены/ключи, права на API и что команда идёт от holix.\n"
            f"STDOUT:\n{output or '(пусто)'}\nSTDERR:\n{error or '(пусто)'}"
        )
    return None


def _format_process_result(
    *,
    returncode: int,
    output: str,
    error: str,
    command: str = "",
) -> str:
    access = _format_access_denial(returncode=returncode, output=output, error=error)
    if access:
        return access
    from core.runtime.terminal_result import format_process_result

    return format_process_result(
        returncode=returncode,
        output=output,
        error=error,
        command=command,
    )


def _spawn_kwargs() -> dict:
    """Kwargs so children can be killed as a process group on POSIX."""
    from core.security.process_env import agent_process_env

    kwargs = dict(subprocess_shell_kwargs())
    if not IS_WINDOWS:
        # New session → killpg works for shell pipelines.
        kwargs["start_new_session"] = True
    kwargs["env"] = agent_process_env()
    return kwargs


async def _kill_process_tree(process: asyncio.subprocess.Process) -> None:
    if process.returncode is not None:
        return
    try:
        if not IS_WINDOWS and process.pid:
            try:
                os.killpg(process.pid, 9)
            except (ProcessLookupError, PermissionError, OSError):
                process.kill()
        else:
            process.kill()
    except ProcessLookupError:
        return
    try:
        await asyncio.wait_for(process.wait(), timeout=1.0)
    except (TimeoutError, ProcessLookupError):
        pass


async def _continue_in_background(
    process: asyncio.subprocess.Process,
    comm: asyncio.Task,
    *,
    command: str,
    timeout: int,
    profile: str,
    conversation_id: str,
    cwd: str | None,
) -> str:
    """Keep a timed-out foreground command as a same-chat background task.

    The communicate task is already reading the pipes. Adopting it avoids a
    second drain. When this chat already has eight running tasks, the process
    is stopped and the caller gets the historical timeout error.
    """
    from core.runtime.agent_tasks import get_agent_task_registry, started_task_message

    launched = await get_agent_task_registry().adopt_communicate(
        process=process,
        comm=comm,
        command=command,
        profile=profile,
        conversation_id=conversation_id,
        cwd=cwd,
    )
    if isinstance(launched, str):
        if not comm.done():
            comm.cancel()
            try:
                await comm
            except (asyncio.CancelledError, Exception):
                pass
        await _kill_process_tree(process)
        return f"Error: Command timed out after {timeout} seconds"
    return (
        f"{started_task_message(launched)} "
        f"Foreground wait of {timeout}s ended; the command is still running."
    )


async def _communicate_with_cancel(
    process: asyncio.subprocess.Process,
    *,
    timeout: float,
    command: str = "",
    stdin: bytes | None = None,
) -> tuple[bytes, bytes]:
    """Wait for process output, honouring cooperative cancel and hard timeout.

    After ~60s, if the command is still running and the process tree has a
    TCP LISTEN socket, raise :class:`PromoteForegroundService` so the caller
    can restart it as a tracked background process. Long one-shots
    (``cargo test``, ``mvn package``, ``pytest``) are never promoted.
    """
    from core.runtime.turn_steer import SteerInterrupt, steer_requested
    from core.tools.execution_context import is_run_cancelled

    comm = asyncio.create_task(process.communicate(input=stdin))
    loop = asyncio.get_running_loop()
    started = loop.time()
    deadline = started + max(0.1, float(timeout))
    poll = 0.2
    watch_after = service_watch_after()
    watch_interval = service_watch_interval()
    # First listen-check fires as soon as ``watch_after`` elapses.
    last_watch = started - watch_interval
    watch_command = (command or "").strip()
    allow_watch = bool(watch_command) and not is_long_oneshot_job(watch_command)
    handoff = False

    try:
        while not comm.done():
            if is_run_cancelled():
                await _kill_process_tree(process)
                raise asyncio.CancelledError("run cancelled")
            if steer_requested():
                await _kill_process_tree(process)
                raise SteerInterrupt()

            now = loop.time()
            remaining = deadline - now
            if remaining <= 0:
                handoff = True
                raise ForegroundToBackground(process, comm)

            if (
                allow_watch
                and process.returncode is None
                and (now - started) >= watch_after
                and (now - last_watch) >= watch_interval
            ):
                last_watch = now
                pid = int(process.pid or 0)
                ports = await asyncio.to_thread(listen_ports_for_pid_tree, pid)
                if ports:
                    if not comm.done():
                        comm.cancel()
                        try:
                            await comm
                        except (asyncio.CancelledError, Exception):
                            pass
                    await _kill_process_tree(process)
                    raise PromoteForegroundService(ports)

            wait_s = min(poll, remaining)
            try:
                return await asyncio.wait_for(asyncio.shield(comm), timeout=wait_s)
            except TimeoutError:
                continue
        return await comm
    finally:
        if not handoff and not comm.done():
            comm.cancel()
            try:
                await comm
            except (asyncio.CancelledError, Exception):
                pass


def _promote_label(command: str) -> str:
    text = (command or "").strip()
    if not text:
        return "promoted-service"
    token = text.split()[0]
    return (token or "promoted-service")[:120]


async def _promote_to_background(
    command: str,
    *,
    cwd: str | None,
    ports: list[int],
    profile: str = "",
    conversation_id: str = "",
    because: str = "foreground",
) -> str:
    """Kill already happened; start the same command via the bg registry."""
    from core.runtime.port_utils import force_free_ports
    from core.tools.background_process import _chat_id_from_bridge, _run_start_or_restart
    from core.tools.execution_context import get_conversation_id, get_profile_name

    if ports:
        await asyncio.to_thread(force_free_ports, ports)

    from core.runtime.background_process import get_background_process_registry

    registry = get_background_process_registry()
    port_txt = ", ".join(str(p) for p in ports) if ports else "unknown"
    prof = (profile or "").strip() or get_profile_name()
    conv = (conversation_id or "").strip() or get_conversation_id()
    try:
        body = await _run_start_or_restart(
            registry,
            command=command,
            label=_promote_label(command),
            working_directory=cwd or "",
            conversation_id=conv,
            profile=prof,
            chat_id=_chat_id_from_bridge(),
            startup_wait_seconds=3.0,
            restart=False,
        )
    except Exception as exc:
        return (
            f"Error: Command ran in the foreground for over a minute and "
            f"opened TCP listen port(s) {port_txt} — this is a service, not "
            f"a one-shot job. It was stopped. Restart it with "
            f"start_background_process using the same command.\n"
            f"Auto-restart failed: {exc}"
        )
    if because == "task":
        lead = (
            f"This was started as a background task, but it is a service "
            f"(listening on {port_txt}). The task was stopped and the same "
            f"command was restarted with start_background_process."
        )
    elif because == "requested":
        lead = (
            "This command is a long-running service, so it was started with "
            "start_background_process instead of a background task."
        )
    else:
        lead = (
            f"The command kept running for over a minute and opened TCP listen "
            f"port(s) {port_txt} — this is a service, not a long one-shot "
            f"(compile/test). It was stopped in the foreground and restarted "
            f"via start_background_process."
        )
    if body.startswith("Error:"):
        return f"{lead} Restart it with start_background_process if it is not running.\n{body}"
    return (
        f"{lead}\n\n"
        f"{body}\n\n"
        "Use check_background_process / stop_background_process from now on. "
        "Do not launch this command via run_terminal_command again."
    )


class TerminalTool(BaseTool):
    """Tool for executing terminal commands safely."""

    def __init__(self):
        super().__init__()
        self.name = "run_terminal_command"
        self.description = (
            "Execute a terminal command and return its output. "
            "On POSIX, cwd and environment persist for this conversation "
            "(PTY). `/pty reset` starts a fresh shell; `/pty off` uses one-shot. "
            "Shell operators (&&, |, >, etc.) are supported. "
            "Always use this for tests, builds, linters, installs, and git "
            "(`pytest`, `uv run pytest`, `npm test`, `cargo test`, `mvn test`). "
            "Pass background=true for a long one-shot job so this chat stays free: "
            "you get a task id now and are woken with the output when it exits. "
            "That is the same agent, not a sub-agent and not start_background_process. "
            "Do NOT send those to start_background_process. "
            "Do NOT use this for long-running bots/servers "
            "(uvicorn, cargo run, go run, java -jar, npm run dev, …). "
            "background=true on a server starts start_background_process "
            "instead of a task. A task that later opens a listen port is moved "
            "the same way. "
            "If a missed server stays in the foreground for over a minute and "
            "opens a listen port, this tool stops it and restarts it in the background. "
            "Permission errors (sudo/root) are returned as clear access-denied messages. "
            "Do not use this for another machine: call ssh_exec instead of ssh, scp, or sftp."
        )
        self.risk_level = "high"
        self.parameters = {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "The terminal command to execute",
                },
                "timeout": {
                    "type": "integer",
                    "description": (
                        "Seconds to wait in the foreground (default: 30). "
                        "When the command is still running, it continues as a "
                        "background task and this tool returns. Ignored when background=true."
                    ),
                    "default": 30,
                },
                "background": {
                    "type": "boolean",
                    "description": (
                        "Run a finite command in the background and return immediately. "
                        "The same agent is notified with the output when it exits. "
                        "Use for long tests, builds, and installs. "
                        "A server command is started as a tracked process instead."
                    ),
                    "default": False,
                },
                "description": {
                    "type": "string",
                    "description": "Short label for a background task, shown while it runs and in the completion notice.",
                },
            },
            "required": ["command"],
        }

    async def execute(
        self,
        command: str,
        timeout: int = 30,
        background: bool = False,
        description: str = "",
    ) -> str:
        """Execute a terminal command with timeout.

        Simple commands run via exec; compound shell syntax uses a real shell.
        """
        if not settings.enable_terminal_tool:
            return "Error: Terminal tool is disabled (HOLIX_ENABLE_TERMINAL_TOOL=false)"

        from core.runtime.turn_steer import SteerInterrupt, steer_requested
        from core.tools.execution_context import is_run_cancelled

        if is_run_cancelled():
            return "Error: Run cancelled — terminal command not started."
        if steer_requested():
            return "Interrupted: a new instruction arrived — command not started."

        from core.tools.apply_patch import ApplyPatchTool, extract_apply_patch_document

        patch_doc = extract_apply_patch_document(command)
        if patch_doc is not None:
            result = await ApplyPatchTool().execute(patch=patch_doc)
            return (
                "Do not shell out to apply_patch; call the apply_patch tool directly "
                "next time.\n" + result
            )

        if is_introspect_command(command):
            return INTROSPECT_REFUSAL

        redirected = raw_ssh_redirect(command)
        if redirected:
            return redirected

        # Nudge away from untracked long-running bots/servers.
        # Do not treat `pip install uvicorn` as launching uvicorn.
        # background=true still goes through the safety checks, then starts a
        # tracked service instead of an agent task.
        if _is_untracked_long_running_command(command) and not background:
            from core.tools.execution_context import is_from_code_mode

            if is_from_code_mode():
                starter = (
                    "`tools.start_background_process(command=..., description=...)` "
                    "inside this `run_code` program"
                )
            else:
                starter = "**start_background_process** with the same command"
            return (
                "Error: This looks like a **long-running** bot/server "
                "(uvicorn, cargo run, go run, java -jar, dotnet run, "
                "npm run dev, docker compose up, …). "
                "Do **not** launch it via run_terminal_command (it will not be "
                "tracked after reboot and can conflict with Holix Telegram). "
                f"Use {starter} instead, "
                "then check_background_process / stop_background_process. "
                "Never start a second Telegram long-poll with the same bot token "
                "as holix-gateway (TelegramConflictError). "
                "Installing packages and running tests/builds "
                "(`pip install`, `cargo test`, `go test`, `mvn package`) is fine "
                "here; only *starting* the server belongs in start_background_process."
            )

        # The full command allowlist is optional; destructive patterns are a
        # separate guard that can be turned off entirely for trusted hosts.
        check_danger = dangerous_patterns_enabled()
        if terminal_whitelist_enabled():
            command_whitelist.apply_extra(terminal_whitelist_extra())
            allowed, reason = command_whitelist.is_command_allowed(
                command,
                check_dangerous=check_danger,
            )
            if not allowed:
                return f"Error: Command blocked by safety policy. {reason}"
        elif check_danger:
            blocked_danger, danger_reason = command_whitelist.blocks_dangerous_patterns(command)
            if blocked_danger:
                return f"Error: Command blocked by safety policy. {danger_reason}"

        try:
            from core.tools.execution_context import (
                get_conversation_id,
                get_profile_name,
                get_workspace_root,
                is_workspace_jail_enabled,
            )
            from core.workspace import get_configured_workspace_root, get_effective_workspace_root

            jail = is_workspace_jail_enabled()
            # Jail root (None when jail off) — used for cwd + path escape checks.
            root = get_effective_workspace_root()
            root_s = str(root) if root is not None else None
            # Configured profile workspace even when jail is off — needed so
            # commands may touch .../profiles/<name>/workspace without being
            # treated as a secrets-path hit.
            configured_ws = (get_workspace_root() or "").strip() or None
            secrets_allow = root_s or configured_ws

            blocked, reason = _blocked_sensitive_path_access(
                command,
                jail_enabled=jail,
                workspace_root=secrets_allow,
            )
            if blocked:
                return f"Error: Command blocked. {reason}"

            allowed, jail_reason = validate_workspace_command(
                command,
                root_s,
                jail_enabled=jail,
            )
            if not allowed:
                return f"Error: Command blocked. {jail_reason}"

            if jail and root is None:
                return "Error: Workspace jail is enabled but no workspace root is configured."

            from core.git.attribution import attribute_agent_commit

            command = attribute_agent_commit(command)

            # Match file tools: relative commands start in the profile workspace
            # even when jail is off (process CWD is often $HOME / the TUI launch dir).
            configured = get_configured_workspace_root()
            cwd_path = root if root is not None else configured
            cwd: str | None = str(cwd_path) if cwd_path is not None else None
            from core.runtime.pty_session import PtyUnavailable, pty_enabled, run_in_pty

            profile_name = get_profile_name()
            conversation_id = get_conversation_id()
            if not background and pty_enabled(
                profile=profile_name, conversation_id=conversation_id
            ):
                try:
                    return await run_in_pty(
                        command,
                        timeout=float(timeout or 30),
                        cwd=cwd,
                        workspace_root=root_s or configured_ws,
                        jail_enabled=jail,
                        profile=profile_name,
                        conversation_id=conversation_id,
                    )
                except PtyUnavailable:
                    pass

            use_shell = command_needs_shell(command)
            if use_shell:
                from core.runtime.terminal_result import with_pipefail

                command = with_pipefail(command)
            spawn_kw = _spawn_kwargs()
            argv: list[str] | None = None
            if not use_shell:
                try:
                    argv = shlex.split(command, posix=not IS_WINDOWS)
                except ValueError as exc:
                    return f"Error: Invalid command syntax: {exc}"
                if not argv:
                    return "Error: Empty command"

            try:
                from core.security.os_sandbox import (
                    SandboxUnavailable,
                    confine_argv,
                    confine_shell_command,
                )
                from core.security.permission_preset import sandbox_mode_for_session
                from core.tools.execution_context import get_conversation_id, get_profile_name

                mode = sandbox_mode_for_session(
                    get_profile_name(),
                    get_conversation_id(),
                    jail_enabled=jail,
                )
                if mode != "danger-full-access":
                    if use_shell:
                        argv = confine_shell_command(
                            command,
                            mode=mode,
                            workspace_root=root_s or configured_ws,
                            cwd=cwd,
                        )
                    else:
                        argv = confine_argv(
                            argv or [],
                            mode=mode,
                            workspace_root=root_s or configured_ws,
                            cwd=cwd,
                        )
                    use_shell = False
                    env = dict(spawn_kw.get("env") or {})
                    env["HOLIX_SANDBOX"] = mode
                    spawn_kw = {**spawn_kw, "env": env}
            except SandboxUnavailable as exc:
                return f"Error: {exc}"

            if background and _is_untracked_long_running_command(command):
                from core.runtime.port_utils import parse_listen_ports

                return await _promote_to_background(
                    command,
                    cwd=cwd,
                    ports=parse_listen_ports(command),
                    profile=profile_name or "",
                    conversation_id=conversation_id or "",
                    because="requested",
                )

            if background:
                from core.runtime.agent_tasks import get_agent_task_registry, started_task_message

                launched = await get_agent_task_registry().launch_shell(
                    command=command,
                    description=description,
                    profile=profile_name or "default",
                    conversation_id=conversation_id or "default",
                    cwd=cwd,
                    use_shell=use_shell,
                    argv=argv,
                    spawn_kw=spawn_kw,
                )
                if isinstance(launched, str):
                    return launched
                return started_task_message(launched)

            if use_shell:
                process = await asyncio.create_subprocess_shell(
                    command,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    cwd=cwd,
                    **spawn_kw,
                )
            else:
                process = await asyncio.create_subprocess_exec(
                    *(argv or []),
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    cwd=cwd,
                    **spawn_kw,
                )

            try:
                stdout, stderr = await _communicate_with_cancel(
                    process,
                    timeout=float(timeout or 30),
                    command=command,
                )

                from core.memory.tool_content import truncate_terminal_output

                output = truncate_terminal_output(
                    sanitize_paths_in_text(stdout.decode("utf-8", errors="replace"))
                )
                error = truncate_terminal_output(
                    sanitize_paths_in_text(stderr.decode("utf-8", errors="replace")),
                    max_chars=8_192,
                )
                return _format_process_result(
                    returncode=process.returncode or 0,
                    output=output,
                    error=error,
                    command=command,
                )

            except PromoteForegroundService as promo:
                await _kill_process_tree(process)
                return await _promote_to_background(
                    command,
                    cwd=cwd,
                    ports=promo.ports,
                )
            except ForegroundToBackground as handoff:
                return await _continue_in_background(
                    handoff.process,
                    handoff.comm,
                    command=command,
                    timeout=int(timeout or 30),
                    profile=profile_name or "default",
                    conversation_id=conversation_id or "default",
                    cwd=cwd,
                )
            except TimeoutError:
                await _kill_process_tree(process)
                return f"Error: Command timed out after {timeout} seconds"
            except asyncio.CancelledError:
                await _kill_process_tree(process)
                raise
            except SteerInterrupt:
                await _kill_process_tree(process)
                raise

        except SteerInterrupt:
            raise
        except Exception as e:
            return f"Error executing command: {str(e)}"
