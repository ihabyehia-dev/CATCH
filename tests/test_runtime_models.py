
import json
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from catch.runtime.enums import ExecutionOutcome
from catch.runtime.models import (
    RUNTIME_SCHEMA_VERSION,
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


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("max_snapshot_bytes", 0),
        ("max_snapshot_entries", 0),
        ("max_output_bytes", 0),
        ("memory_bytes", 0),
        ("cpu_limit", 0),
        ("cpu_limit", float("inf")),
        ("cpu_limit", float("nan")),
        ("max_processes", 0),
    ],
)
def test_invalid_budget_limits(field: str, value: float) -> None:
    with pytest.raises(ValueError):
        ExecutionBudget(**{field: value})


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


def test_runtime_schema_version() -> None:
    assert RUNTIME_SCHEMA_VERSION == 1


def test_budget_serialization() -> None:
    budget = ExecutionBudget(
        timeout_seconds=15.0,
        max_processes=8,
    )
    data = budget.to_dict()

    assert data["timeout_seconds"] == 15.0
    assert data["max_processes"] == 8
    assert data["memory_bytes"] == 2147483648
    assert json.loads(json.dumps(data)) == data


def test_request_serialization() -> None:
    request = ExecutionRequest(
        root=Path("example"),
        argv=("python", "-m", "pytest"),
        trusted_local=False,
    )
    data = request.to_dict()

    assert data["schema_version"] == 1
    assert data["root"] == "example"
    assert data["argv"] == ["python", "-m", "pytest"]
    assert data["trusted_local"] is False
    assert data["budget"] == request.budget.to_dict()
    assert json.loads(json.dumps(data)) == data


def test_result_serialization() -> None:
    result = ExecutionResult(
        outcome=ExecutionOutcome.FAILED,
        exit_code=2,
        stdout="test output",
        stderr="test error",
        duration_seconds=1.25,
        backend="docker",
        output_truncated=True,
    )
    data = result.to_dict()

    assert data == {
        "schema_version": 1,
        "outcome": "failed",
        "exit_code": 2,
        "stdout": "test output",
        "stderr": "test error",
        "duration_seconds": 1.25,
        "backend": "docker",
        "output_truncated": True,
    }
    assert json.loads(json.dumps(data)) == data


@pytest.mark.parametrize("outcome", list(ExecutionOutcome))
def test_every_outcome_serializes(outcome: ExecutionOutcome) -> None:
    result = ExecutionResult(outcome=outcome)
    assert result.to_dict()["outcome"] == outcome.value


def test_models_remain_immutable() -> None:
    result = ExecutionResult(outcome=ExecutionOutcome.SUCCESS)

    with pytest.raises(FrozenInstanceError):
        result.exit_code = 1
