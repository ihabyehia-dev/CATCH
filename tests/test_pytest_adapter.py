import json
import sys
from pathlib import Path

import pytest

from catch.runtime.backends.local import LocalBackend
from catch.runtime.enums import ExecutionOutcome
from catch.runtime.models import ExecutionResult
from catch.testing.pytest_adapter import _decode, run_pytest


def test_pytest_integration(tmp_path: Path) -> None:
    (tmp_path / "test_example.py").write_text(
        "import pytest\n"
        "def test_pass(): assert True\n"
        "def test_fail(): assert False\n"
        "@pytest.mark.skip(reason='later')\n"
        "def test_skip(): pass\n"
        "@pytest.fixture\n"
        "def broken(): raise RuntimeError('setup broken')\n"
        "def test_error(broken): pass\n",
        encoding="utf-8",
    )
    result = run_pytest(
        LocalBackend(),
        tmp_path,
        trusted_local=True,
        python_executable=sys.executable,
        args=("-q", "-p", "no:cacheprovider"),
    )
    assert result.report_complete, result.error
    assert result.counts == {"passed": 1, "failed": 1, "skipped": 1, "error": 1}
    assert result.execution.outcome == ExecutionOutcome.FAILED
    assert result.to_dict()["schema_version"] == 1
    assert json.loads(json.dumps(result.to_dict()))["framework"] == "pytest"


def test_explicit_local_trust(tmp_path: Path) -> None:
    result = run_pytest(LocalBackend(), tmp_path, python_executable=sys.executable)
    assert not result.report_complete
    assert result.execution.outcome == ExecutionOutcome.POLICY_VIOLATION


def test_missing_pytest_report(tmp_path: Path) -> None:
    class Backend:
        def execute(self, request):
            return ExecutionResult(
                outcome=ExecutionOutcome.FAILED,
                exit_code=5,
                stderr="CATCH_PYTEST_MISSING",
            )

    result = run_pytest(Backend(), tmp_path)
    assert not result.report_complete
    assert "not installed" in result.error


def test_truncation(tmp_path: Path) -> None:
    class Backend:
        def execute(self, request):
            return ExecutionResult(
                outcome=ExecutionOutcome.FAILED,
                output_truncated=True,
            )

    result = run_pytest(Backend(), tmp_path)
    assert not result.report_complete
    assert "truncated" in result.error


@pytest.mark.parametrize("payload", ["", "bad", "\nCATCH_PYTEST_REPORT_END_V1"])
def test_invalid_envelope(payload: str) -> None:
    assert _decode(payload) is None


def test_invalid_args(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        run_pytest(LocalBackend(), tmp_path, args=("\x00",))
