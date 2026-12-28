"""calculate accepts arithmetic only."""

from __future__ import annotations

import pytest
from core.tools.code_executor import MathCalculatorTool, _eval_math


@pytest.fixture
def calc() -> MathCalculatorTool:
    return MathCalculatorTool()


@pytest.mark.asyncio
async def test_calculate_keeps_ordinary_math(calc: MathCalculatorTool) -> None:
    assert "4" in await calc.execute("2 + 2")
    assert "4" in await calc.execute("sqrt(16)")
    assert "3.14" in await calc.execute("pi")
    assert await calc.execute("2 ** 10") == "Result: 1024"
    assert "1" in await calc.execute("sin(pi/2)")


def test_calculate_rejects_python_syntax() -> None:
    for expression in (
        "(1).__class__",
        "abs.__globals__",
        "[n for n in (1,)]",
        "(lambda: 1)()",
        "numbers[0]",
        "'x'",
        "__import__('math')",
    ):
        with pytest.raises(ValueError):
            _eval_math(expression)


def test_calculate_rejects_huge_work() -> None:
    with pytest.raises(ValueError, match="factorial"):
        _eval_math("factorial(1001)")
    with pytest.raises(ValueError, match="exponent"):
        _eval_math("2 ** 100000")


@pytest.mark.asyncio
async def test_calculate_reports_rejected_syntax(calc: MathCalculatorTool) -> None:
    result = await calc.execute("(1).__class__")
    assert result.startswith("Error:")
    assert "Result:" not in result
    assert "<class" not in result
