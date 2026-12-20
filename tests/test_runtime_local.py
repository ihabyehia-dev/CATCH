import sys
from pathlib import Path

from catch.runtime.backends.local import LocalBackend
from catch.runtime.enums import ExecutionOutcome
from catch.runtime.models import ExecutionBudget, ExecutionRequest


def test_local_available() -> None:
    assert LocalBackend().is_available()


def test_untrusted_execution(tmp_path: Path) -> None:
    request = ExecutionRequest(
        root=tmp_path,
        argv=(sys.executable, "-c", "print('hello')"),
    )
    result = LocalBackend().execute(request)
    assert result.outcome == ExecutionOutcome.POLICY_VIOLATION


def test_successful_execution(tmp_path: Path) -> None:
    request = ExecutionRequest(
        root=tmp_path,
        argv=(sys.executable, "-c", "print('hello')"),
        trusted_local=True,
    )
    result = LocalBackend().execute(request)
    assert result.outcome == ExecutionOutcome.SUCCESS
    assert result.exit_code == 0
    assert result.stdout.strip() == "hello"


def test_failed_execution(tmp_path: Path) -> None:
    request = ExecutionRequest(
        root=tmp_path,
        argv=(sys.executable, "-c", "raise SystemExit(7)"),
        trusted_local=True,
    )
    result = LocalBackend().execute(request)
    assert result.outcome == ExecutionOutcome.FAILED
    assert result.exit_code == 7


def test_timeout(tmp_path: Path) -> None:
    request = ExecutionRequest(
        root=tmp_path,
        argv=(sys.executable, "-c", "import time; time.sleep(10)"),
        trusted_local=True,
        budget=ExecutionBudget(timeout_seconds=0.5),
    )
    result = LocalBackend().execute(request)
    assert result.outcome == ExecutionOutcome.TIMEOUT


def test_bounded_output(tmp_path: Path) -> None:
    request = ExecutionRequest(
        root=tmp_path,
        argv=(sys.executable, "-c", "print('x' * 100000)"),
        trusted_local=True,
        budget=ExecutionBudget(max_output_bytes=1024),
    )
    result = LocalBackend().execute(request)
    assert result.outcome == ExecutionOutcome.SUCCESS
    assert result.output_truncated
    assert len(result.stdout.encode()) <= 1024


def test_invalid_directory(tmp_path: Path) -> None:
    request = ExecutionRequest(
        root=tmp_path / "missing",
        argv=(sys.executable, "--version"),
        trusted_local=True,
    )
    result = LocalBackend().execute(request)
    assert result.outcome == ExecutionOutcome.INFRASTRUCTURE_FAILURE


def test_missing_executable(tmp_path: Path) -> None:
    request = ExecutionRequest(
        root=tmp_path,
        argv=(str(tmp_path / "missing-executable"),),
        trusted_local=True,
    )
    result = LocalBackend().execute(request)
    assert result.outcome == ExecutionOutcome.INFRASTRUCTURE_FAILURE
