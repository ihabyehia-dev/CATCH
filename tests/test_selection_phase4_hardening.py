"""Safety regression tests for the audited Phase 4/Phase 3 integration."""

from __future__ import annotations

from pathlib import Path

import pytest

from catch.runtime.enums import ExecutionOutcome
from catch.runtime.models import ExecutionResult
from catch.selection.pytest_pure import run_pure_pytest
from test_selection_pytest_differential import _project


class RecordingBackend:
    def __init__(self, result: ExecutionResult) -> None:
        self.result = result
        self.calls = 0

    def execute(self, request: object) -> ExecutionResult:
        self.calls += 1
        return self.result


@pytest.mark.parametrize(
    ("outcome", "exit_code", "truncated"),
    [
        (ExecutionOutcome.TIMEOUT, None, False),
        (ExecutionOutcome.POLICY_VIOLATION, None, False),
        (ExecutionOutcome.INFRASTRUCTURE_FAILURE, None, False),
        (ExecutionOutcome.SUCCESS, 0, True),
        (ExecutionOutcome.SUCCESS, None, False),
    ],
)
def test_backend_cannot_report_success_on_incomplete_execution(
    tmp_path: Path,
    outcome: ExecutionOutcome,
    exit_code: int | None,
    truncated: bool,
) -> None:
    root = _project(tmp_path / "repo", modules=2, changed=1, failing=False)
    backend = RecordingBackend(
        ExecutionResult(
            outcome=outcome,
            exit_code=exit_code,
            output_truncated=truncated,
        )
    )
    result = run_pure_pytest(root, backend=backend)  # type: ignore[arg-type]
    assert backend.calls == 1
    assert result.status == "execution_error"
    assert result.returncode is None


def test_invalid_timeout_does_not_execute(tmp_path: Path) -> None:
    root = _project(tmp_path / "repo", modules=2, changed=1, failing=False)
    backend = RecordingBackend(
        ExecutionResult(outcome=ExecutionOutcome.SUCCESS, exit_code=0)
    )
    result = run_pure_pytest(root, timeout=float("nan"), backend=backend)  # type: ignore[arg-type]
    assert result.status == "fallback"
    assert backend.calls == 0


def test_conftest_rejection_does_not_execute(tmp_path: Path) -> None:
    root = _project(tmp_path / "repo", modules=2, changed=1, failing=False)
    (root / "tests" / "conftest.py").write_text(
        "def pytest_sessionstart(session): pass\n"
    )
    backend = RecordingBackend(
        ExecutionResult(outcome=ExecutionOutcome.SUCCESS, exit_code=0)
    )
    result = run_pure_pytest(root, backend=backend)  # type: ignore[arg-type]
    assert result.status == "fallback"
    assert backend.calls == 0


@pytest.mark.parametrize("exit_code", [2, 3, 4, 5, 127])
def test_pytest_non_test_failure_exit_codes_fail_closed(
    tmp_path: Path,
    exit_code: int,
) -> None:
    root = _project(tmp_path / "repo", modules=2, changed=1, failing=False)
    backend = RecordingBackend(
        ExecutionResult(
            outcome=ExecutionOutcome.FAILED,
            exit_code=exit_code,
        )
    )
    result = run_pure_pytest(root, backend=backend)  # type: ignore[arg-type]
    assert result.status == "execution_error"
    assert result.returncode is None
    assert str(exit_code) in result.reasons[0]


@pytest.mark.parametrize("exit_code", [0, 1])
def test_pytest_normal_exit_codes_remain_visible(
    tmp_path: Path,
    exit_code: int,
) -> None:
    root = _project(tmp_path / "repo", modules=2, changed=1, failing=False)
    backend = RecordingBackend(
        ExecutionResult(
            outcome=ExecutionOutcome.SUCCESS
            if exit_code == 0
            else ExecutionOutcome.FAILED,
            exit_code=exit_code,
        )
    )
    result = run_pure_pytest(root, backend=backend)  # type: ignore[arg-type]
    assert result.status == "optimized"
    assert result.returncode == exit_code
