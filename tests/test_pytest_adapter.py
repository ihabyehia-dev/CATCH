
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
    assert result.counts == {
        "passed": 1,
        "failed": 1,
        "skipped": 1,
        "error": 1,
        "xfail": 0,
        "xpass": 0,
    }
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


@pytest.mark.parametrize(
    ("stderr", "expected"),
    [
        (
            "CATCH_PYTEST_INTERNAL_ERROR: ValueError",
            "Pytest initialization failed (ValueError); no structured report received",
        ),
        (
            "CATCH_PYTEST_INTERNAL_ERROR: ValueError('secret-token')",
            "Pytest initialization failed (ValueError); no structured report received",
        ),
        (
            "CATCH_PYTEST_INTERNAL_ERROR: RuntimeError('secret-token')",
            "Pytest initialization failed (internal error); no structured report received",
        ),
        (
            "secret-token",
            "No valid structured pytest report received",
        ),
    ],
)
def test_missing_report_diagnostics_are_safe(
    tmp_path: Path,
    stderr: str,
    expected: str,
) -> None:
    class Backend:
        def execute(self, request):
            return ExecutionResult(
                outcome=ExecutionOutcome.FAILED,
                exit_code=6,
                stderr=stderr,
            )

    result = run_pytest(Backend(), tmp_path)

    assert not result.report_complete
    assert result.error == expected
    assert "secret-token" not in result.error
    assert result.execution.exit_code == 6


@pytest.mark.parametrize(
    "option",
    ["python_files", "python_classes"],
)
def test_pytest_invalid_ini_type_produces_safe_diagnostic(
    tmp_path: Path,
    option: str,
) -> None:
    (tmp_path / "test_example.py").write_text(
        "def test_example(): assert True\n",
        encoding="utf-8",
    )
    (tmp_path / "conftest.py").write_text(
        "def pytest_addoption(parser):\n"
        f"    parser.addini('{option}', 'invalid type', type='')\n",
        encoding="utf-8",
    )

    result = run_pytest(
        LocalBackend(),
        tmp_path,
        trusted_local=True,
        python_executable=sys.executable,
        args=("-q", "-p", "no:cacheprovider"),
    )

    assert not result.report_complete
    assert result.execution.exit_code == 6
    assert result.error == (
        "Pytest initialization failed (ValueError); "
        "no structured report received"
    )


@pytest.mark.parametrize("payload", ["", "bad", "\nCATCH_PYTEST_REPORT_END_V1"])
def test_invalid_envelope(payload: str) -> None:
    assert _decode(payload) is None


def test_invalid_args(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        run_pytest(LocalBackend(), tmp_path, args=("\x00",))


def test_pytest_reports_xfail_and_nonstrict_xpass(tmp_path: Path) -> None:
    (tmp_path / "test_outcomes.py").write_text(
        "import pytest\n"
        "@pytest.mark.xfail(reason='known defect')\n"
        "def test_xfail(): assert False\n"
        "@pytest.mark.xfail(reason='fixed unexpectedly')\n"
        "def test_xpass(): assert True\n"
        "def test_pass(): assert True\n",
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
    assert result.execution.outcome == ExecutionOutcome.SUCCESS
    assert result.execution.exit_code == 0
    assert result.counts == {
        "passed": 1,
        "failed": 0,
        "skipped": 0,
        "error": 0,
        "xfail": 1,
        "xpass": 1,
    }
    assert result.to_dict()["counts"] == result.counts
    by_nodeid = {test.nodeid: test for test in result.tests}
    assert by_nodeid["test_outcomes.py::test_xfail"].outcome == "xfail"
    assert "known defect" in by_nodeid["test_outcomes.py::test_xfail"].message
    assert by_nodeid["test_outcomes.py::test_xpass"].outcome == "xpass"
    assert "fixed unexpectedly" in by_nodeid["test_outcomes.py::test_xpass"].message
    assert by_nodeid["test_outcomes.py::test_pass"].outcome == "passed"


def test_pytest_strict_xpass_is_a_failure(tmp_path: Path) -> None:
    (tmp_path / "test_strict.py").write_text(
        "import pytest\n"
        "@pytest.mark.xfail(strict=True, reason='must fail')\n"
        "def test_strict_xpass(): assert True\n"
        "def test_pass(): assert True\n",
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
    assert result.execution.outcome == ExecutionOutcome.FAILED
    assert result.execution.exit_code == 1
    assert result.counts == {
        "passed": 1,
        "failed": 1,
        "skipped": 0,
        "error": 0,
        "xfail": 0,
        "xpass": 0,
    }
    failed = [test for test in result.tests if test.outcome == "failed"]
    assert len(failed) == 1
    assert failed[0].nodeid.endswith("test_strict_xpass")
    assert "XPASS(strict)" in failed[0].message


def test_decode_accepts_six_outcomes_and_invalid_byte_noise() -> None:
    payload = {
        "schema_version": 1,
        "exit_code": 0,
        "tests": [
            {
                "nodeid": f"tests/test_a.py::test_{outcome}",
                "outcome": outcome,
                "duration_seconds": 0.01,
                "message": "ok",
            }
            for outcome in (
                "passed",
                "failed",
                "skipped",
                "error",
                "xfail",
                "xpass",
            )
        ],
    }
    stdout = (
        "noise \ufffd before\r\n"
        + "CATCH_PYTEST_REPORT_START_V1\r\n"
        + json.dumps(payload, ensure_ascii=True, separators=(",", ":"))
        + "\r\nCATCH_PYTEST_REPORT_END_V1\r\n"
        + "noise \ufffd after"
    )

    decoded = _decode(stdout)

    assert decoded is not None
    tests, code = decoded
    assert code == 0
    assert [test.outcome for test in tests] == [
        "passed",
        "failed",
        "skipped",
        "error",
        "xfail",
        "xpass",
    ]


def test_run_pytest_parses_envelope_despite_replacement_noise(tmp_path: Path) -> None:
    envelope = {
        "schema_version": 1,
        "exit_code": 0,
        "tests": [
            {
                "nodeid": "test_a.py::test_ok",
                "outcome": "passed",
                "duration_seconds": 0.1,
                "message": "caf\ufffd",
            }
        ],
    }

    class Backend:
        def execute(self, request):
            return ExecutionResult(
                outcome=ExecutionOutcome.SUCCESS,
                exit_code=0,
                stdout=(
                    "\ufffd noisy output\nCATCH_PYTEST_REPORT_START_V1\n"
                    + json.dumps(envelope, ensure_ascii=True, separators=(",", ":"))
                    + "\nCATCH_PYTEST_REPORT_END_V1\n\ufffd trailing"
                ),
            )

    result = run_pytest(Backend(), tmp_path)

    assert result.report_complete
    assert result.counts["passed"] == 1
    assert result.tests[0].message == "caf\ufffd"


def test_run_pytest_passes_snapshot_source_separately_from_isolation(
    tmp_path: Path,
) -> None:
    class RecordingBackend:
        def __init__(self) -> None:
            self.request = None

        def execute(self, request):
            self.request = request
            return ExecutionResult(outcome=ExecutionOutcome.FAILED, exit_code=5)

    backend = RecordingBackend()
    run_pytest(backend, tmp_path, snapshot_source=True, isolated_pytest=False)
    assert backend.request is not None
    assert backend.request.snapshot_source is True
    assert backend.request.isolated_pytest is False
