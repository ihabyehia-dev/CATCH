from pathlib import Path

import pytest

from catch.runtime.enums import ExecutionOutcome
from catch.runtime.models import (
    ExecutionBudget,
    ExecutionRequest,
    ExecutionResult,
)


def test_default_budget() -> None:
    budget = ExecutionBudget()
    assert budget.timeout_seconds == 300
    assert budget.max_processes == 64


@pytest.mark.parametrize("timeout", [0.0, -1.0, float("inf"), float("nan")])
def test_invalid_timeout(timeout: float) -> None:
    with pytest.raises(ValueError):
        ExecutionBudget(timeout_seconds=timeout)


def test_empty_command() -> None:
    with pytest.raises(ValueError):
        ExecutionRequest(root=Path("."), argv=())


def test_null_byte_command() -> None:
    with pytest.raises(ValueError):
        ExecutionRequest(root=Path("."), argv=("python", "\x00"))


def test_local_execution_not_trusted_by_default() -> None:
    request = ExecutionRequest(
        root=Path("."),
        argv=("python", "--version"),
    )
    assert request.trusted_local is False


def test_execution_result() -> None:
    result = ExecutionResult(
        outcome=ExecutionOutcome.SUCCESS,
        exit_code=0,
    )
    assert result.exit_code == 0
    assert not result.output_truncated
