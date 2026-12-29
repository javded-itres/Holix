"""A cron gate is one plain command. Empty output skips the agent."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class GateDecision:
    skip: bool
    output: str = ""
    reason: str = ""


async def evaluate_gate(command: str, *, cwd: str | None, timeout_s: float = 20.0) -> GateDecision:
    """Run *command*. Skip the model when it finds nothing or fails.

    Non-empty stdout and exit 0 means the agent should run. The stdout is
    included in the prompt. A non-zero exit, a timeout, or empty stdout skips
    the run so a quiet tick does not spend tokens.
    """
    text = (command or "").strip()
    if not text:
        return GateDecision(skip=False)
    from core.security.safety import command_whitelist
    from core.tools.terminal import dangerous_patterns_enabled

    if dangerous_patterns_enabled():
        blocked, why = command_whitelist.blocks_dangerous_patterns(text)
        if blocked:
            return GateDecision(skip=True, reason=f"gate blocked: {why}")

    proc = await asyncio.create_subprocess_shell(
        text,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=cwd or None,
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout_s)
    except TimeoutError:
        proc.kill()
        try:
            await proc.wait()
        except ProcessLookupError:
            pass
        return GateDecision(skip=True, reason="gate timed out")
    out = stdout.decode("utf-8", errors="replace").strip()
    err = stderr.decode("utf-8", errors="replace").strip()
    if proc.returncode != 0:
        detail = err or out or f"exit {proc.returncode}"
        return GateDecision(skip=True, reason=f"gate failed: {detail[:500]}")
    if not out:
        return GateDecision(skip=True, reason="gate found nothing")
    return GateDecision(skip=False, output=out[:8000])
