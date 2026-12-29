"""MCPManager — manages connections to one or more MCP servers and exposes Holix tools."""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any

from core.mcp.config import MCPServerConfig, validate_server_config
from core.mcp.tool import MCPTool
from core.mcp.uvx_compat import normalize_mcp_servers_uvx

logger = logging.getLogger(__name__)


def _mcp_profile() -> str:
    """Profile that owns the OAuth token file for this connection."""
    try:
        from core.tools.execution_context import get_profile_name

        scoped = (get_profile_name() or "").strip()
        if scoped:
            return scoped
    except Exception:
        pass
    return (os.environ.get("HOLIX_PROFILE") or "default").strip() or "default"


def open_mcp_errlog(server_name: str):
    """Append a stdio MCP server's stderr to a file, not the TUI terminal.

    A crashing server (bad ``--repository``, missing binary) writes a traceback
    to stderr. The MCP client inherits the terminal by default, which tears
    down the full-screen TUI.
    """
    from datetime import datetime

    from core.platform_compat import resolve_holix_home

    path = resolve_holix_home() / "logs" / "mcp-stderr.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a", encoding="utf-8", errors="replace")
    handle.write(f"\n--- {datetime.now().isoformat(timespec='seconds')} {server_name} ---\n")
    handle.flush()
    return handle


try:
    from mcp.client.sse import sse_client
    from mcp.client.stdio import stdio_client

    from mcp import ClientSession, StdioServerParameters

    MCP_AVAILABLE = True
except Exception:  # pragma: no cover
    MCP_AVAILABLE = False
    ClientSession = None  # type: ignore
    StdioServerParameters = None  # type: ignore


class MCPManager:
    """Manages long-lived connections to MCP servers using dedicated keeper tasks.

    This avoids "exit cancel scope in different task" errors from anyio by ensuring
    that the stdio_client / ClientSession context managers are always entered and
    exited (via cancellation) from within their own dedicated asyncio task.

    Usage:
        mgr = MCPManager(servers)
        await mgr.connect_all()
        ... use tools ...
        await mgr.disconnect_all()
    """

    def __init__(self, servers: dict[str, dict[str, Any]]):
        # Pin MCP SDK 1.x for uvx reference servers (mcp 2.x renames McpError→MCPError).
        self._raw = normalize_mcp_servers_uvx(servers or {})
        self._configs: dict[str, MCPServerConfig] = {}
        for name, data in self._raw.items():
            try:
                cfg = MCPServerConfig.from_dict(name, data)
                errs = validate_server_config(cfg)
                if errs:
                    logger.warning("MCP server %s config invalid: %s", name, errs)
                    continue
                self._configs[name] = cfg
            except Exception as e:
                logger.warning("Skipping bad MCP server %s: %s", name, e)

        self._sessions: dict[str, ClientSession] = {}
        self._discovered_tools: dict[str, list[dict[str, Any]]] = {}
        self._keeper_tasks: dict[str, asyncio.Task] = {}
        self._ready_events: dict[str, asyncio.Event] = {}
        self._last_errors: dict[str, str] = {}
        self._connected = False
        self._lock = asyncio.Lock()
        # Optional sync callback(name) after list_tools (or failure). Used to
        # harvest adapters when a slow npx server becomes ready after timeout.
        self.on_tools_ready: Any = None

    @property
    def available_servers(self) -> list[str]:
        return list(self._configs.keys())

    def server_status(self) -> list[dict[str, Any]]:
        """Per-server ready/error/tool-count snapshot for /mcp tools."""
        rows: list[dict[str, Any]] = []
        for name in self._configs:
            ready = bool(self._ready_events.get(name) and self._ready_events[name].is_set())
            rows.append(
                {
                    "name": name,
                    "ready": ready,
                    "connected": name in self._sessions,
                    "tools": len(self._discovered_tools.get(name) or []),
                    "error": self._last_errors.get(name) or "",
                }
            )
        return rows

    def _mark_ready(
        self,
        name: str,
        tools: list[dict[str, Any]],
        error: str | None = None,
    ) -> None:
        self._discovered_tools[name] = tools
        if error:
            self._last_errors[name] = error
        ev = self._ready_events.setdefault(name, asyncio.Event())
        ev.set()
        cb = self.on_tools_ready
        if callable(cb):
            try:
                cb(name)
            except Exception:
                logger.debug("on_tools_ready failed for %s", name, exc_info=True)

    async def ensure_server(self, name: str, data: dict[str, Any]) -> str:
        """Start one server, or keep the connection that is already up.

        Returns ``started``, ``already_running``, or ``unavailable``.
        A running server is not restarted: its process still has the old command.
        """
        cfg = MCPServerConfig.from_dict(name, data)
        errs = validate_server_config(cfg)
        if errs:
            raise ValueError("; ".join(errs))
        async with self._lock:
            self._raw[name] = dict(data)
            self._configs[name] = cfg
            existing = self._keeper_tasks.get(name)
            if existing is not None and not existing.done():
                return "already_running"
            if not MCP_AVAILABLE:
                return "unavailable"
            self._ready_events[name] = asyncio.Event()
            self._last_errors.pop(name, None)
            task = asyncio.create_task(self._keep_server(name, cfg), name=f"mcp-keeper-{name}")
            self._keeper_tasks[name] = task
            self._connected = True
            return "started"

    async def connect_all(self) -> None:
        if not MCP_AVAILABLE:
            logger.warning("mcp package not available; MCP support disabled")
            return
        async with self._lock:
            if self._connected:
                return
            self._discovered_tools = {}
            for name, cfg in list(self._configs.items()):
                if name in self._keeper_tasks:
                    continue
                task = asyncio.create_task(self._keep_server(name, cfg), name=f"mcp-keeper-{name}")
                self._keeper_tasks[name] = task
            self._connected = True
            logger.info("MCPManager keeper tasks started for %d servers", len(self._keeper_tasks))

    async def wait_ready(
        self, server_names: list[str] | None = None, timeout: float = 10.0
    ) -> dict[str, bool]:
        """Wait (up to timeout) for the given servers (or all) to finish initialize + list_tools.

        Returns dict of name -> succeeded (reached ready state).
        This helps with slow first-time npx/uvx downloads and auth for servers like context7.
        """
        names = list(server_names) if server_names is not None else list(self._configs.keys())
        if not names:
            return {}

        async def _wait_one(name: str) -> tuple[str, bool]:
            ev = self._ready_events.get(name)
            if ev is None:
                ev = asyncio.Event()
                self._ready_events[name] = ev
            if ev.is_set():
                return name, name not in self._last_errors
            try:
                await asyncio.wait_for(ev.wait(), timeout=timeout)
                return name, name not in self._last_errors
            except TimeoutError:
                return name, False

        pairs = await asyncio.gather(*(_wait_one(name) for name in names))
        return dict(pairs)

    async def _keep_server(self, name: str, cfg: MCPServerConfig) -> None:
        """Dedicated task that owns the lifetime of one MCP connection."""
        session: ClientSession | None = None
        errlog = None
        try:
            from core.mcp.remote_bridge import bridge_http_to_stdio

            cfg = bridge_http_to_stdio(cfg, profile=_mcp_profile())
            if cfg.transport == "stdio":
                if not cfg.command:
                    return
                params = StdioServerParameters(
                    command=cfg.command,
                    args=cfg.args or [],
                    env={**os.environ, **(cfg.env or {})},
                    cwd=cfg.cwd,
                )
                errlog = open_mcp_errlog(name)
                async with stdio_client(params, errlog=errlog) as (read, write):
                    async with ClientSession(read, write) as sess:
                        await sess.initialize()
                        session = sess
                        self._sessions[name] = session
                        # discover tools
                        try:
                            tools_resp = await sess.list_tools()
                            tools = []
                            for t in getattr(tools_resp, "tools", []):
                                tools.append(
                                    {
                                        "name": getattr(t, "name", ""),
                                        "description": getattr(t, "description", "") or "",
                                        "inputSchema": getattr(t, "inputSchema", {})
                                        or {"type": "object", "properties": {}},
                                    }
                                )
                            self._mark_ready(name, tools)
                        except Exception as disc_err:
                            logger.warning("MCP tool discovery failed for %s: %s", name, disc_err)
                            self._mark_ready(name, [], error=f"discovery: {disc_err}")
                        # Park until cancelled. Use a simple event that never sets.
                        await asyncio.Event().wait()
            else:  # sse
                if not cfg.url:
                    return
                # Headers from env: MCP_HEADER_Authorization → Authorization, etc.
                # (Claude plugins and Studio MCP editor store secrets this way.)
                headers: dict[str, str] = {}
                for ek, ev in (cfg.env or {}).items():
                    if not ek.startswith("MCP_HEADER_") or not ev:
                        continue
                    headers[ek[len("MCP_HEADER_") :]] = str(ev)
                async with sse_client(
                    cfg.url,
                    headers=headers or None,
                    timeout=float(cfg.timeout or 60.0),
                ) as (read, write):
                    async with ClientSession(read, write) as sess:
                        await sess.initialize()
                        session = sess
                        self._sessions[name] = session
                        try:
                            tools_resp = await sess.list_tools()
                            tools = []
                            for t in getattr(tools_resp, "tools", []):
                                tools.append(
                                    {
                                        "name": getattr(t, "name", ""),
                                        "description": getattr(t, "description", "") or "",
                                        "inputSchema": getattr(t, "inputSchema", {})
                                        or {"type": "object", "properties": {}},
                                    }
                                )
                            self._mark_ready(name, tools)
                        except Exception as disc_err:
                            logger.warning("MCP tool discovery failed for %s: %s", name, disc_err)
                            self._mark_ready(name, [], error=f"discovery: {disc_err}")
                        await asyncio.Event().wait()
        except asyncio.CancelledError:
            logger.info("MCP keeper for %s cancelled (normal shutdown)", name)
            raise
        except Exception as exc:
            from core.mcp.validate import format_mcp_error

            msg = format_mcp_error(exc)
            logger.error("MCP keeper for %s failed: %s", name, msg)
            self._mark_ready(name, [], error=msg)
        finally:
            if errlog is not None:
                try:
                    errlog.close()
                except Exception:
                    pass
            self._sessions.pop(name, None)
            self._discovered_tools.pop(name, None)
            # The async with blocks will handle proper __aexit__ for stdio_client / ClientSession
            # because exit happens inside this task (on cancellation or exception).

    async def disconnect_all(self) -> None:
        async with self._lock:
            tasks_to_cancel = []
            for name, task in list(self._keeper_tasks.items()):
                if not task.done():
                    task.cancel()
                    tasks_to_cancel.append(task)
            if tasks_to_cancel:
                await asyncio.gather(*tasks_to_cancel, return_exceptions=True)
            self._keeper_tasks.clear()
            self._sessions.clear()
            self._discovered_tools.clear()
            self._ready_events.clear()
            self._last_errors.clear()
            self._connected = False
            logger.info("MCPManager disconnected")

    def get_tool_adapters(self, enabled_server_names: list[str] | None = None) -> list[MCPTool]:
        """Return MCPTool adapters for the enabled servers (or all if None/empty)."""
        enabled = set(enabled_server_names) if enabled_server_names else set(self._configs.keys())
        adapters: list[MCPTool] = []
        for srv_name in enabled:
            if srv_name not in self._sessions:
                continue
            cfg = self._configs.get(srv_name)
            if not cfg:
                continue
            for t in self._discovered_tools.get(srv_name, []):
                adapters.append(
                    MCPTool(
                        server_name=srv_name,
                        tool_name=t["name"],
                        description=t.get("description", ""),
                        input_schema=t.get("inputSchema", {}),
                        manager=self,
                        risk_level=cfg.default_risk_level,
                    )
                )
        return adapters

    async def call_tool(
        self,
        server_name: str,
        tool_name: str,
        arguments: dict[str, Any],
        progress_callback: Any | None = None,
    ) -> Any:
        session = self._sessions.get(server_name)
        if not session:
            raise RuntimeError(f"MCP server not connected: {server_name}")
        result = await self._invoke(session, tool_name, arguments or {}, progress_callback)

        # Some MCP SDKs / servers return structured error results
        is_error = getattr(result, "isError", False) or (
            isinstance(result, dict) and result.get("isError")
        )
        if hasattr(result, "content"):
            contents = []
            for c in result.content:
                if hasattr(c, "text"):
                    contents.append(c.text)
                else:
                    contents.append(str(c))
            text = "\n".join(contents)
            if is_error:
                raise RuntimeError(text or "MCP tool returned error")
            return {"content": [{"type": "text", "text": x} for x in contents]}
        if is_error:
            # Structured error without content
            raise RuntimeError(str(result))
        return result

    async def _invoke(
        self,
        session: Any,
        tool_name: str,
        arguments: dict[str, Any],
        progress_callback: Any | None,
    ) -> Any:
        import inspect

        if progress_callback is None:
            return await session.call_tool(tool_name, arguments)

        def _forward(*args: Any, **kwargs: Any) -> None:
            progress = kwargs.get("progress", args[0] if args else 0)
            total = kwargs.get("total", args[1] if len(args) > 1 else None)
            message = kwargs.get("message", args[2] if len(args) > 2 else "")
            try:
                progress_callback(progress, total, message)
            except Exception:
                logger.debug("MCP progress callback failed", exc_info=True)

        try:
            params = inspect.signature(session.call_tool).parameters
        except (TypeError, ValueError):
            params = {}
        if "progress_callback" in params:
            return await session.call_tool(tool_name, arguments, progress_callback=_forward)
        return await session.call_tool(tool_name, arguments)

    async def __aenter__(self):
        await self.connect_all()
        return self

    async def __aexit__(self, *a):
        await self.disconnect_all()
