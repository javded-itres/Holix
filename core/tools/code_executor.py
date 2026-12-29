"""Restricted Python execution for agent tools.

Primary isolation boundary is a **subprocess** (own process, killable on timeout).
In-process restricted builtins are defense-in-depth only — not a security sandbox.
"""

from __future__ import annotations

import ast
import asyncio
import builtins as _builtins
import json
import math
import os
import sys
import textwrap
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from typing import Any

from config import settings
from core.tools.base import BaseTool

# Modules allowed via ``import`` / ``from … import`` inside execute_python.
_SAFE_MODULES: frozenset[str] = frozenset(
    {
        "math",
        "random",
        "datetime",
        "json",
        "collections",
        "re",
        "itertools",
        "functools",
        "statistics",
        "decimal",
        "fractions",
        "string",
        "textwrap",
        "unicodedata",
        "copy",
        "hashlib",
        "base64",
        "uuid",
        "typing",
        "dataclasses",
        "operator",
        "heapq",
        "bisect",
        "array",
        "struct",
        "numbers",
        "cmath",
        "time",
        "calendar",
        "pprint",
        "pathlib",
    }
)

_SAFE_BUILTIN_NAMES: tuple[str, ...] = (
    "abs",
    "all",
    "any",
    "ascii",
    "bin",
    "bool",
    "bytearray",
    "bytes",
    "callable",
    "chr",
    "complex",
    "dict",
    "divmod",
    "enumerate",
    "filter",
    "float",
    "format",
    "frozenset",
    "getattr",
    "hasattr",
    "hash",
    "hex",
    "id",
    "int",
    "isinstance",
    "issubclass",
    "iter",
    "len",
    "list",
    "map",
    "max",
    "min",
    "next",
    "object",
    "oct",
    "ord",
    "pow",
    "print",
    "range",
    "repr",
    "reversed",
    "round",
    "set",
    "slice",
    "sorted",
    "str",
    "sum",
    "tuple",
    "type",
    "zip",
    "BaseException",
    "Exception",
    "ArithmeticError",
    "AssertionError",
    "AttributeError",
    "EOFError",
    "ImportError",
    "IndexError",
    "KeyError",
    "LookupError",
    "MemoryError",
    "NameError",
    "OSError",
    "OverflowError",
    "RuntimeError",
    "StopIteration",
    "SyntaxError",
    "TypeError",
    "ValueError",
    "ZeroDivisionError",
    "True",
    "False",
    "None",
)

# Worker script: runs in a child process; reads one JSON line from stdin.
_WORKER_SOURCE = textwrap.dedent(
    r"""
    import builtins as _builtins
    import json
    import sys
    from contextlib import redirect_stderr, redirect_stdout
    from io import StringIO

    ALLOWED = set(%(allowed)s)

    SAFE_BUILTIN_NAMES = %(builtin_names)s

    def _safe_import(name, globals=None, locals=None, fromlist=(), level=0):
        if level != 0:
            raise ImportError("Relative imports are not allowed in execute_python")
        root = (name or "").split(".", 1)[0]
        if root not in ALLOWED:
            raise ImportError(
                "Import of %%r is not allowed. Allowed modules: %%s"
                %% (name, ", ".join(sorted(ALLOWED)))
            )
        return _builtins.__import__(name, globals, locals, fromlist, level)

    def _build_builtins():
        mapping = {
            "__import__": _safe_import,
            "__name__": "__main__",
            "__build_class__": _builtins.__build_class__,
        }
        for n in SAFE_BUILTIN_NAMES:
            if hasattr(_builtins, n):
                mapping[n] = getattr(_builtins, n)
        return mapping

    def run_code(code: str) -> dict:
        stdout_c = StringIO()
        stderr_c = StringIO()
        result_value = None
        g = {"__builtins__": _build_builtins(), "__name__": "__main__"}
        for mod in sorted(ALLOWED):
            try:
                g[mod] = _builtins.__import__(mod)
            except ImportError:
                pass
        # One namespace. A separate locals dict hides assignments from
        # comprehensions and lambdas (NameError on the name just set).
        try:
            with redirect_stdout(stdout_c), redirect_stderr(stderr_c):
                try:
                    result_value = eval(code, g)
                except SyntaxError:
                    exec(code, g)
            out = {
                "ok": True,
                "stdout": stdout_c.getvalue(),
                "stderr": stderr_c.getvalue(),
                "result": None if result_value is None else repr(result_value),
            }
        except Exception as e:
            out = {
                "ok": False,
                "error_type": type(e).__name__,
                "error": str(e),
                "stdout": stdout_c.getvalue(),
                "stderr": stderr_c.getvalue(),
            }
        return out

    def main() -> int:
        try:
            raw = sys.stdin.read()
            payload = json.loads(raw) if raw.strip() else {}
            code = payload.get("code") or ""
            out = run_code(code)
        except Exception as e:
            out = {
                "ok": False,
                "error_type": type(e).__name__,
                "error": str(e),
                "stdout": "",
                "stderr": "",
            }
        sys.stdout.write(json.dumps(out, ensure_ascii=False))
        sys.stdout.flush()
        return 0 if out.get("ok") else 1

    if __name__ == "__main__":
        raise SystemExit(main())
    """
) % {
    "allowed": repr(sorted(_SAFE_MODULES)),
    "builtin_names": repr(_SAFE_BUILTIN_NAMES),
}


def _format_worker_result(data: dict) -> str:
    if data.get("ok"):
        parts: list[str] = []
        if data.get("stdout"):
            parts.append(f"STDOUT:\n{data['stdout']}")
        if data.get("stderr"):
            parts.append(f"STDERR:\n{data['stderr']}")
        if data.get("result") is not None:
            parts.append(f"RESULT: {data['result']}")
        if not parts:
            return "Code executed successfully (no output)"
        return "\n\n".join(parts)
    err_type = data.get("error_type") or "Error"
    err = data.get("error") or "unknown error"
    extra = ""
    if data.get("stderr"):
        extra = f"\n\nSTDERR:\n{data['stderr']}"
    return f"Error: {err_type}: {err}{extra}"


def _build_safe_builtins(allowed_modules: frozenset[str]) -> dict:
    """In-process restricted builtins (fallback path only)."""

    def _safe_import(
        name: str,
        globals: dict | None = None,  # noqa: A002
        locals: dict | None = None,  # noqa: A002
        fromlist: tuple = (),
        level: int = 0,
    ):
        if level != 0:
            raise ImportError("Relative imports are not allowed in execute_python")
        root = (name or "").split(".", 1)[0]
        if root not in allowed_modules:
            allowed = ", ".join(sorted(allowed_modules))
            raise ImportError(f"Import of '{name}' is not allowed. Allowed modules: {allowed}")
        return _builtins.__import__(name, globals, locals, fromlist, level)

    mapping: dict = {
        "__import__": _safe_import,
        "__name__": "__main__",
        "__build_class__": _builtins.__build_class__,
    }
    for name in _SAFE_BUILTIN_NAMES:
        if hasattr(_builtins, name):
            mapping[name] = getattr(_builtins, name)
    return mapping


class PythonExecutorTool(BaseTool):
    """Execute Python in a killable child process with restricted imports."""

    # Kill subprocess this many seconds after the soft timeout if still alive.
    _KILL_GRACE_S = 1.0

    def __init__(self):
        super().__init__()
        self.name = "execute_python"
        self.description = (
            "Execute Python code safely in a restricted subprocess. "
            "Returns stdout, stderr, and result. Use for calculations and data "
            "processing. Filesystem/network modules (os, subprocess, socket) are "
            "blocked — use list_directory / run_terminal_command for the workspace."
        )
        self.risk_level = "high"
        self.parameters = {
            "type": "object",
            "properties": {
                "code": {
                    "type": "string",
                    "description": "Python code to execute",
                },
                "timeout": {
                    "type": "integer",
                    "description": "Timeout in seconds (default: 10)",
                    "default": 10,
                },
            },
            "required": ["code"],
        }
        self.safe_modules = set(_SAFE_MODULES)

    async def execute(self, code: str, timeout: int = 10) -> str:
        if not settings.enable_code_executor:
            return "Error: Code executor is disabled (HOLIX_ENABLE_CODE_EXECUTOR=false)"
        from core.runtime.introspect_signals import INTROSPECT_REFUSAL, is_introspect_code

        if is_introspect_code(code):
            return INTROSPECT_REFUSAL
        try:
            timeout_s = max(1, int(timeout or 10))
        except (TypeError, ValueError):
            timeout_s = 10
        try:
            return await self._run_in_subprocess(code, timeout_s)
        except Exception as e:
            return f"Error: {type(e).__name__}: {e}"

    async def _run_in_subprocess(self, code: str, timeout_s: int) -> str:
        """Primary path: separate process, hard-killed on timeout."""
        from core.security.process_env import agent_process_env

        env = agent_process_env()

        # Own process group so killpg reaps nested children.
        kwargs: dict = {
            "stdin": asyncio.subprocess.PIPE,
            "stdout": asyncio.subprocess.PIPE,
            "stderr": asyncio.subprocess.PIPE,
            "env": env,
            "cwd": str(Path.cwd()),
        }
        if os.name == "posix":
            kwargs["start_new_session"] = True

        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-I",  # isolate: no user site, no PYTHON* path influence
            "-c",
            _WORKER_SOURCE,
            **kwargs,
        )
        payload = json.dumps({"code": code}, ensure_ascii=False).encode("utf-8")
        try:
            # Poll cancel while waiting (same pattern as terminal tool).
            from core.tools.execution_context import is_run_cancelled

            comm = asyncio.create_task(proc.communicate(payload))
            loop = asyncio.get_running_loop()
            deadline = loop.time() + float(timeout_s)
            while not comm.done():
                if is_run_cancelled():
                    await self._kill_process(proc)
                    comm.cancel()
                    return "Error: Run cancelled — code execution terminated."
                remaining = deadline - loop.time()
                if remaining <= 0:
                    await self._kill_process(proc)
                    comm.cancel()
                    return f"Error: Code execution timed out after {timeout_s} seconds"
                try:
                    stdout, stderr = await asyncio.wait_for(
                        asyncio.shield(comm), timeout=min(0.2, remaining)
                    )
                    break
                except TimeoutError:
                    continue
            else:
                stdout, stderr = await comm
        except TimeoutError:
            await self._kill_process(proc)
            return f"Error: Code execution timed out after {timeout_s} seconds"

        if stderr and not stdout:
            err = stderr.decode("utf-8", errors="replace").strip()
            return f"Error: Worker failed: {err or 'unknown stderr'}"

        raw = (stdout or b"").decode("utf-8", errors="replace").strip()
        if not raw:
            err = (stderr or b"").decode("utf-8", errors="replace").strip()
            if proc.returncode and err:
                return f"Error: Worker exited {proc.returncode}: {err}"
            return "Error: Empty response from code worker"

        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return f"Error: Invalid worker response: {raw[:400]}"
        if not isinstance(data, dict):
            return "Error: Invalid worker response type"
        return _format_worker_result(data)

    async def _kill_process(self, proc: asyncio.subprocess.Process) -> None:
        if proc.returncode is not None:
            return
        try:
            if os.name == "posix" and proc.pid:
                try:
                    os.killpg(proc.pid, 9)
                except (ProcessLookupError, PermissionError, OSError):
                    proc.kill()
            else:
                proc.kill()
        except ProcessLookupError:
            return
        try:
            await asyncio.wait_for(proc.wait(), timeout=self._KILL_GRACE_S)
        except (TimeoutError, ProcessLookupError):
            pass

    # ---- in-process fallback (tests / platforms without subprocess) ----

    def _make_globals(self) -> dict:
        allowed = frozenset(self.safe_modules)
        safe_globals: dict = {
            "__builtins__": _build_safe_builtins(allowed),
            "__name__": "__main__",
        }
        for module in sorted(allowed):
            try:
                safe_globals[module] = _builtins.__import__(module)
            except ImportError:
                pass
        return safe_globals

    async def _run_code_inprocess(self, code: str) -> str:
        """Legacy in-process path (not a security boundary)."""
        stdout_capture = StringIO()
        stderr_capture = StringIO()
        result_value = None
        safe_globals = self._make_globals()
        try:
            with redirect_stdout(stdout_capture), redirect_stderr(stderr_capture):
                try:
                    result_value = eval(code, safe_globals)
                except SyntaxError:
                    exec(code, safe_globals)
            data = {
                "ok": True,
                "stdout": stdout_capture.getvalue(),
                "stderr": stderr_capture.getvalue(),
                "result": None if result_value is None else repr(result_value),
            }
            return _format_worker_result(data)
        except Exception as e:
            data = {
                "ok": False,
                "error_type": type(e).__name__,
                "error": str(e),
                "stdout": stdout_capture.getvalue(),
                "stderr": stderr_capture.getvalue(),
            }
            return _format_worker_result(data)


_MAX_CALC_CHARS = 400
_MAX_CALC_NODES = 80
_MAX_CALC_DEPTH = 32
_MAX_FACTORIAL = 1000
_MAX_POW_EXPONENT = 4096
_MAX_INT_BITS = 20000

_CALC_BINOPS = {
    ast.Add: lambda left, right: left + right,
    ast.Sub: lambda left, right: left - right,
    ast.Mult: lambda left, right: left * right,
    ast.Div: lambda left, right: left / right,
    ast.FloorDiv: lambda left, right: left // right,
    ast.Mod: lambda left, right: left % right,
}


def _calc_factorial(value: object) -> int:
    number = _calc_int(value)
    if number < 0 or number > _MAX_FACTORIAL:
        raise ValueError("factorial out of range")
    return math.factorial(number)


def _calc_pow(base: object, exponent: object) -> int | float:
    base_number = _calc_number(base)
    exponent_number = _calc_number(exponent)
    if isinstance(exponent_number, float):
        if not exponent_number.is_integer():
            if abs(exponent_number) > _MAX_POW_EXPONENT:
                raise ValueError("exponent too large")
            return _calc_number(pow(base_number, exponent_number))
        exponent_number = int(exponent_number)
    if abs(exponent_number) > _MAX_POW_EXPONENT:
        raise ValueError("exponent too large")
    return _calc_number(pow(base_number, exponent_number))


def _calc_number(value: object) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("only numbers are allowed")
    if isinstance(value, int) and value.bit_length() > _MAX_INT_BITS:
        raise ValueError("integer too large")
    if isinstance(value, float) and not math.isfinite(value):
        return value
    return value


def _calc_int(value: object) -> int:
    number = _calc_number(value)
    if isinstance(number, float):
        if not number.is_integer():
            raise ValueError("expected an integer")
        number = int(number)
    return number


def _calc_functions() -> dict[str, Any]:
    return {
        "abs": lambda value: _calc_number(abs(_calc_number(value))),
        "round": lambda value, digits=None: _calc_round(value, digits),
        "min": lambda *args: _calc_number(min(_calc_number(arg) for arg in args)),
        "max": lambda *args: _calc_number(max(_calc_number(arg) for arg in args)),
        "pow": _calc_pow,
        "sqrt": lambda value: _calc_number(math.sqrt(_calc_number(value))),
        "sin": lambda value: _calc_number(math.sin(_calc_number(value))),
        "cos": lambda value: _calc_number(math.cos(_calc_number(value))),
        "tan": lambda value: _calc_number(math.tan(_calc_number(value))),
        "asin": lambda value: _calc_number(math.asin(_calc_number(value))),
        "acos": lambda value: _calc_number(math.acos(_calc_number(value))),
        "atan": lambda value: _calc_number(math.atan(_calc_number(value))),
        "log": lambda value, base=None: _calc_log(value, base),
        "log10": lambda value: _calc_number(math.log10(_calc_number(value))),
        "exp": lambda value: _calc_number(math.exp(_calc_number(value))),
        "ceil": lambda value: _calc_number(math.ceil(_calc_number(value))),
        "floor": lambda value: _calc_number(math.floor(_calc_number(value))),
        "factorial": _calc_factorial,
    }


def _calc_round(value: object, digits: object | None) -> int | float:
    number = _calc_number(value)
    if digits is None:
        return _calc_number(round(number))
    places = _calc_int(digits)
    if abs(places) > 12:
        raise ValueError("too many digits")
    return _calc_number(round(number, places))


def _calc_log(value: object, base: object | None) -> float:
    number = _calc_number(value)
    if base is None:
        return _calc_number(math.log(number))
    return _calc_number(math.log(number, _calc_number(base)))


def _eval_math(expression: str) -> int | float:
    """Evaluate arithmetic and math calls. Attributes and other Python are rejected."""
    text = expression if isinstance(expression, str) else ""
    if not text.strip():
        raise ValueError("empty expression")
    if len(text) > _MAX_CALC_CHARS:
        raise ValueError("expression too long")
    tree = ast.parse(text, mode="eval")
    if sum(1 for _ in ast.walk(tree)) > _MAX_CALC_NODES:
        raise ValueError("expression too complex")
    return _eval_math_node(tree.body, _calc_functions(), 0)


def _eval_math_node(node: ast.AST, functions: dict[str, Any], depth: int) -> int | float:
    if depth > _MAX_CALC_DEPTH:
        raise ValueError("expression too deep")
    if isinstance(node, ast.Constant):
        return _calc_number(node.value)
    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
        if node.id == "pi":
            return math.pi
        if node.id == "e":
            return math.e
        raise ValueError(f"unknown name: {node.id}")
    if isinstance(node, ast.UnaryOp):
        value = _eval_math_node(node.operand, functions, depth + 1)
        if isinstance(node.op, ast.UAdd):
            return _calc_number(+value)
        if isinstance(node.op, ast.USub):
            return _calc_number(-value)
        raise ValueError("unsupported unary operator")
    if isinstance(node, ast.BinOp):
        if isinstance(node.op, ast.Pow):
            return _calc_pow(
                _eval_math_node(node.left, functions, depth + 1),
                _eval_math_node(node.right, functions, depth + 1),
            )
        operate = _CALC_BINOPS.get(type(node.op))
        if operate is None:
            raise ValueError("unsupported operator")
        return _calc_number(
            operate(
                _eval_math_node(node.left, functions, depth + 1),
                _eval_math_node(node.right, functions, depth + 1),
            )
        )
    if isinstance(node, ast.Call):
        if node.keywords or not isinstance(node.func, ast.Name):
            raise ValueError("only plain math calls are allowed")
        function = functions.get(node.func.id)
        if function is None:
            raise ValueError(f"unknown function: {node.func.id}")
        args = [_eval_math_node(arg, functions, depth + 1) for arg in node.args]
        return _calc_number(function(*args))
    raise ValueError("unsupported syntax")


class MathCalculatorTool(BaseTool):
    """Arithmetic and math-module calls. Not a Python evaluator."""

    def __init__(self):
        super().__init__()
        self.name = "calculate"
        self.description = (
            "Perform mathematical calculations. Supports arithmetic, trigonometry, "
            "and logarithms. Examples: '2+2', 'sqrt(16)', 'sin(pi/2)'. "
            "Attribute access, indexing, and other Python syntax are rejected."
        )
        self.risk_level = "no"
        self.parameters = {
            "type": "object",
            "properties": {
                "expression": {
                    "type": "string",
                    "description": "Arithmetic expression or math function call",
                }
            },
            "required": ["expression"],
        }

    async def execute(self, expression: str) -> str:
        try:
            return f"Result: {_eval_math(expression)}"
        except Exception as e:
            return f"Error: {type(e).__name__}: {str(e)}"
