import json
import sys
from pathlib import Path

import pytest

from catch.runtime.backends.local import LocalBackend
from catch.runtime.enums import ExecutionOutcome
from catch.runtime.models import ExecutionResult
from catch.scope.coverage import _decode, run_coverage


def test_scope_local(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text(
        "def f(x):\n    if x:\n        return 1\n    return 0\n"
    )
    (tmp_path / "test_app.py").write_text(
        "from app import f\ndef test_f(): assert f(True) == 1\n"
    )
    result = run_coverage(
        LocalBackend(),
        tmp_path,
        trusted_local=True,
        python_executable=sys.executable,
        source="app.py",
        args=("-q",),
    )
    assert result.report_complete, (result.error, result.execution.stderr)
    assert result.execution.outcome == ExecutionOutcome.SUCCESS
    assert any(f.path == "app.py" for f in result.files)
    assert 0 < result.percent < 100
    assert result.to_dict()["tests"][0]["outcome"] == "passed"


def test_scope_failing_tests_still_report(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("x = 1\n")
    (tmp_path / "test_app.py").write_text("import app\ndef test_fail(): assert False\n")
    result = run_coverage(
        LocalBackend(),
        tmp_path,
        trusted_local=True,
        python_executable=sys.executable,
        source="app.py",
        args=("-q",),
    )
    assert result.report_complete, (result.error, result.execution.stderr)
    assert result.execution.outcome == ExecutionOutcome.FAILED
    assert result.percent == 100


def test_scope_untrusted_local(tmp_path: Path) -> None:
    result = run_coverage(LocalBackend(), tmp_path, python_executable=sys.executable)
    assert not result.report_complete
    assert result.execution.outcome == ExecutionOutcome.POLICY_VIOLATION


@pytest.mark.parametrize("source", ["../outside", "/etc", "C:/outside", ""])
def test_scope_rejects_source(source: str, tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        run_coverage(LocalBackend(), tmp_path, source=source)


def test_scope_bad_reports() -> None:
    assert _decode("") is None
    assert _decode("\nCATCH_SCOPE_START_V1\n{}\nCATCH_SCOPE_END_V1") is None
    payload = {
        "schema_version": 1,
        "exit_code": 0,
        "files": [{"path": "../bad.py", "executable_lines": [1], "missing_lines": []}],
        "tests": [],
    }
    assert (
        _decode(
            "\nCATCH_SCOPE_START_V1\n" + json.dumps(payload) + "\nCATCH_SCOPE_END_V1"
        )
        is None
    )


def test_scope_missing_dependency(tmp_path: Path) -> None:
    class Backend:
        name = "mock"

        def execute(self, request):
            return ExecutionResult(
                outcome=ExecutionOutcome.FAILED,
                exit_code=5,
                stderr="CATCH_SCOPE_MISSING_COVERAGE",
            )

    result = run_coverage(Backend(), tmp_path)
    assert not result.report_complete
    assert "coverage.py" in result.error


def test_scope_truncated(tmp_path: Path) -> None:
    class Backend:
        name = "mock"

        def execute(self, request):
            return ExecutionResult(
                outcome=ExecutionOutcome.SUCCESS, exit_code=0, output_truncated=True
            )

    assert not run_coverage(Backend(), tmp_path).report_complete
