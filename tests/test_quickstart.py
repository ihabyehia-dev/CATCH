"""Beginner quickstart (`catch PATH [--deep]`) tests and safety checks."""

from __future__ import annotations

import json
import subprocess
import sys
import sysconfig
from pathlib import Path
from typing import Any

import pytest

from catch.cli import build_parser, main
from catch.errors import InvalidPathReason, InvalidRepositoryError
from catch.quickstart import (
    DEFAULT_MUTATION_MAX_FILES,
    DEFAULT_MUTATION_MAX_MUTANTS,
    DEFAULT_MUTATION_MAX_PER_FILE,
    DEFAULT_MUTATION_TIMEOUT_SECONDS,
    DEFAULT_TIMEOUT_SECONDS,
    QUICKSTART_SCHEMA_VERSION,
    AnalysisSummary,
    CoverageSummary,
    MutationSummary,
    QuickstartOptions,
    QuickstartReport,
    probe_environment,
    render_quickstart_text,
    run_quickstart,
)
from catch.quickstart import TestsSummary as QuickstartTestsSummary
from catch.runtime.backends.local import LocalBackend
from catch.runtime.enums import ExecutionOutcome
from catch.runtime.models import ExecutionRequest, ExecutionResult
from catch.testing.pytest_adapter import PytestResult
from catch.verify import (
    GateOutcome,
    OverallStatus,
    StageResult,
    StageStatus,
    VerificationReport,
    VerifyOptions,
)
from conftest import write

_NO_CACHE = ("-p", "no:cacheprovider")
_SOURCE = "def add(a: int, b: int) -> int:\n    return a + b\n"
_PASSING_TEST = "from calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n"


def _project(root: Path, *, failing: bool = False, tests: bool = True) -> None:
    write(root, "calc.py", _SOURCE)
    if tests:
        expectation = "== 6" if failing else "== 5"
        write(
            root,
            "test_calc.py",
            _PASSING_TEST.replace("== 5", expectation),
        )


def _run_cli(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", "-m", "catch", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=cwd,
        check=False,
        timeout=120,
    )


def test_quickstart_standard_passes_with_coverage_and_never_mutates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path)

    def forbidden_mutation(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("standard mode must not call the Mutator")

    monkeypatch.setattr("catch.verify.engine.run_mutation", forbidden_mutation)
    report = run_quickstart(
        LocalBackend(),
        tmp_path,
        options=QuickstartOptions(
            trusted_local=True,
            pytest_args=_NO_CACHE,
            timeout_seconds=60.0,
        ),
    )

    assert report.exit_code == 0
    assert report.status == "passed"
    assert report.analysis.status == "passed"
    assert report.analysis.files_total == 2
    assert report.analysis.files_source == 1
    assert report.analysis.files_test == 1
    assert report.tests.status == "passed"
    assert report.tests.passed == 1
    assert report.tests.failed == 0
    assert report.tests.report_complete is True
    assert report.coverage.status == "measured"
    assert report.coverage.percent == 100.0
    assert report.coverage.files_measured >= 1
    assert report.mutation.enabled is False
    assert report.mutation.status == "skipped"
    assert report.mutation.score is None
    assert "--deep" in report.mutation.reason
    assert report.verification.stage("mutation") is None
    assert report.verification.overall is OverallStatus.PASSED

    payload = report.to_dict()
    assert payload["schema_version"] == QUICKSTART_SCHEMA_VERSION
    assert payload["mode"] == "standard"
    assert payload["status"] == "passed"
    assert payload["exit_code"] == 0
    assert payload["mutation"]["status"] == "skipped"
    assert json.loads(json.dumps(payload, sort_keys=True)) == payload

    rendered = render_quickstart_text(report)
    assert rendered.startswith("CATCH - Project Health Check")
    for section in (
        "ANALYSIS",
        "TESTS",
        "COVERAGE",
        "VERIFICATION",
        "MUTATION",
        "OVERALL",
        "NEXT STEPS",
    ):
        assert section in rendered
    assert "Mode: Standard" in rendered
    assert "Line coverage: 100.0%" in rendered
    assert "Status: PASSED" in rendered
    assert "\x1b" not in rendered


def test_quickstart_deep_uses_bounded_mutator_defaults(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path)
    source_path = tmp_path / "calc.py"
    original = source_path.read_bytes()
    import catch.mutator.engine as mutator_engine

    real_run_mutation = mutator_engine.run_mutation
    captured: dict[str, Any] = {}

    def spy_run_mutation(*args: Any, **kwargs: Any) -> Any:
        captured.update(kwargs)
        return real_run_mutation(*args, **kwargs)

    monkeypatch.setattr("catch.verify.engine.run_mutation", spy_run_mutation)
    report = run_quickstart(
        LocalBackend(),
        tmp_path,
        options=QuickstartOptions(
            deep=True,
            trusted_local=True,
            pytest_args=_NO_CACHE,
            timeout_seconds=60.0,
        ),
    )

    assert report.exit_code == 0
    assert report.status == "passed"
    assert captured["max_mutants"] == DEFAULT_MUTATION_MAX_MUTANTS == 10
    assert captured["max_per_file"] == DEFAULT_MUTATION_MAX_PER_FILE == 5
    assert captured["max_files"] == DEFAULT_MUTATION_MAX_FILES == 10
    assert captured["timeout_seconds"] == DEFAULT_MUTATION_TIMEOUT_SECONDS == 60.0
    assert captured["files"] == ("calc.py",)
    assert captured["baseline_args"] == ("-q",)
    assert captured["extra_args"] == _NO_CACHE
    assert captured["trusted_local"] is True
    assert captured["python_executable"] == sys.executable

    mutation = report.mutation
    assert mutation.enabled is True
    assert mutation.status == "completed"
    assert mutation.score == 100.0
    assert mutation.unresolved == 0
    assert mutation.evaluated == mutation.counts["killed"]
    assert mutation.evaluated > 0
    assert mutation.budget == {
        "max_files": 10,
        "max_mutants": 10,
        "max_per_file": 5,
        "timeout_seconds": 60.0,
    }
    assert mutation.report is not None
    assert mutation.report["original_preserved"] is True
    assert mutation.report["workspace_cleaned"] is True
    assert source_path.read_bytes() == original

    payload = report.to_dict()
    assert payload["mode"] == "deep"
    assert payload["mutation"]["status"] == "completed"
    assert payload["mutation"]["score"] == 100.0
    stage = report.verification.stage("mutation")
    assert stage is not None
    assert stage.status is StageStatus.PASSED
    rendered = render_quickstart_text(report)
    assert "Mode: Deep" in rendered
    assert "Status: Completed" in rendered
    assert "Mutation score: 100.0%" in rendered
    assert "No required action" in rendered


def test_quickstart_default_timeouts_remain_300_and_60(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path)
    import catch.mutator.engine as mutator_engine
    import catch.quickstart as quickstart

    real_run_verification = quickstart.run_verification
    captured_verify: dict[str, Any] = {}

    def spy_run_verification(*args: Any, **kwargs: Any) -> Any:
        options = kwargs["options"]
        captured_verify["timeout_seconds"] = options.timeout_seconds
        captured_verify["mutation_timeout_seconds"] = options.mutation_timeout_seconds
        return real_run_verification(*args, **kwargs)

    real_run_mutation = mutator_engine.run_mutation
    captured_mutation: dict[str, Any] = {}

    def spy_run_mutation(*args: Any, **kwargs: Any) -> Any:
        captured_mutation.update(kwargs)
        return real_run_mutation(*args, **kwargs)

    monkeypatch.setattr(quickstart, "run_verification", spy_run_verification)
    monkeypatch.setattr("catch.verify.engine.run_mutation", spy_run_mutation)

    options = QuickstartOptions(deep=True, trusted_local=True, pytest_args=_NO_CACHE)
    assert options.timeout_seconds == DEFAULT_TIMEOUT_SECONDS == 300.0
    assert options.mutation_timeout_seconds is None
    assert options.effective_mutation_timeout_seconds == 60.0
    report = run_quickstart(LocalBackend(), tmp_path, options=options)

    assert report.exit_code == 0
    assert captured_verify == {
        "timeout_seconds": 300.0,
        "mutation_timeout_seconds": 60.0,
    }
    assert captured_mutation["timeout_seconds"] == 60.0
    assert captured_mutation["budget"].timeout_seconds == 60.0
    assert captured_mutation["max_mutants"] == DEFAULT_MUTATION_MAX_MUTANTS == 10
    assert captured_mutation["max_per_file"] == DEFAULT_MUTATION_MAX_PER_FILE == 5
    assert captured_mutation["max_files"] == DEFAULT_MUTATION_MAX_FILES == 10
    assert report.mutation.status == "completed"
    assert report.mutation.budget == {
        "max_files": 10,
        "max_mutants": 10,
        "max_per_file": 5,
        "timeout_seconds": 60.0,
    }
    assert report.mutation.report is not None
    assert report.mutation.report["budget"]["timeout_seconds"] == 60.0
    assert "Mutation timeout: 60s" in render_quickstart_text(report)


def test_quickstart_explicit_timeout_reaches_baseline_and_mutant_budgets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path)
    requests: list[ExecutionRequest] = []

    class RecordingLocalBackend(LocalBackend):
        def execute(self, request: ExecutionRequest) -> ExecutionResult:
            requests.append(request)
            return super().execute(request)

    import catch.mutator.engine as mutator_engine

    real_run_mutation = mutator_engine.run_mutation
    captured_mutation: dict[str, Any] = {}

    def spy_run_mutation(*args: Any, **kwargs: Any) -> Any:
        captured_mutation.update(kwargs)
        return real_run_mutation(*args, **kwargs)

    monkeypatch.setattr("catch.verify.engine.run_mutation", spy_run_mutation)

    report = run_quickstart(
        RecordingLocalBackend(),
        tmp_path,
        options=QuickstartOptions(
            deep=True,
            trusted_local=True,
            pytest_args=_NO_CACHE,
            timeout_seconds=123.0,
            mutation_timeout_seconds=123.0,
        ),
    )

    assert report.exit_code == 0
    assert report.mutation.status == "completed"
    assert captured_mutation["timeout_seconds"] == 123.0
    assert captured_mutation["budget"].timeout_seconds == 123.0
    run_requests = [
        request
        for request in requests
        if not any("CATCH_QUICKSTART_PROBE_V1" in arg for arg in request.argv)
    ]
    # Coverage execution, mutation baseline, and every mutant execution.
    assert len(run_requests) >= 3
    assert [request.budget.timeout_seconds for request in run_requests] == [
        123.0
    ] * len(run_requests)
    assert report.mutation.budget["timeout_seconds"] == 123.0
    assert report.mutation.report is not None
    assert report.mutation.report["baseline"]["outcome"] == "success"
    assert report.mutation.report["budget"]["timeout_seconds"] == 123.0
    assert "Mutation timeout: 123s" in render_quickstart_text(report)


@pytest.mark.parametrize(
    ("extra_args", "expected_test_timeout", "expected_mutation_timeout"),
    [
        ((), 300.0, 60.0),
        (("--timeout", "300"), 300.0, 300.0),
        (("--timeout", "180"), 180.0, 180.0),
    ],
)
def test_cli_quickstart_timeout_distinguishes_explicit_values(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    extra_args: tuple[str, ...],
    expected_test_timeout: float,
    expected_mutation_timeout: float,
) -> None:
    _project(tmp_path)
    import catch.mutator.engine as mutator_engine
    import catch.quickstart as quickstart

    real_run_verification = quickstart.run_verification
    captured_verify: dict[str, float] = {}

    def spy_run_verification(*args: Any, **kwargs: Any) -> Any:
        options = kwargs["options"]
        captured_verify["timeout_seconds"] = options.timeout_seconds
        captured_verify["mutation_timeout_seconds"] = options.mutation_timeout_seconds
        return real_run_verification(*args, **kwargs)

    real_run_mutation = mutator_engine.run_mutation
    captured_mutation: dict[str, Any] = {}

    def spy_run_mutation(*args: Any, **kwargs: Any) -> Any:
        captured_mutation.update(kwargs)
        return real_run_mutation(*args, **kwargs)

    monkeypatch.setattr(quickstart, "run_verification", spy_run_verification)
    monkeypatch.setattr("catch.verify.engine.run_mutation", spy_run_mutation)

    code = main(
        [
            str(tmp_path),
            "--deep",
            "--backend",
            "local",
            "--trust-local",
            "--format",
            "json",
            "--pytest-arg=-p",
            "--pytest-arg=no:cacheprovider",
            *extra_args,
        ]
    )
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert captured.err == ""
    payload = json.loads(captured.out)
    assert payload["mutation"]["status"] == "completed"
    assert payload["mutation"]["budget"]["timeout_seconds"] == (
        expected_mutation_timeout
    )
    assert payload["mutation"]["report"]["budget"]["timeout_seconds"] == (
        expected_mutation_timeout
    )
    assert captured_verify == {
        "timeout_seconds": expected_test_timeout,
        "mutation_timeout_seconds": expected_mutation_timeout,
    }
    assert captured_mutation["timeout_seconds"] == expected_mutation_timeout
    assert captured_mutation["budget"].timeout_seconds == expected_mutation_timeout


def test_cli_quickstart_text_reports_explicit_mutation_timeout(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _project(tmp_path)
    code = main(
        [
            str(tmp_path),
            "--deep",
            "--backend",
            "local",
            "--trust-local",
            "--timeout",
            "180",
            "--pytest-arg=-p",
            "--pytest-arg=no:cacheprovider",
        ]
    )
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert captured.err == ""
    assert "Mode: Deep" in captured.out
    assert "Status: Completed" in captured.out
    assert "Mutation timeout: 180s" in captured.out


def test_quickstart_rejects_invalid_mutation_timeout(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _project(tmp_path)
    for value in (0, -1, float("nan"), float("inf"), float("-inf"), True, "10"):
        with pytest.raises(ValueError, match="mutation timeout"):
            QuickstartOptions(mutation_timeout_seconds=value)  # type: ignore[arg-type]
    for value in ("0", "-1", "nan", "inf"):
        code = main(
            [
                str(tmp_path),
                "--deep",
                "--backend",
                "local",
                "--trust-local",
                f"--timeout={value}",
            ]
        )
        captured = capsys.readouterr()
        assert code == 2
        assert captured.out == ""
        assert "timeout" in captured.err
        assert "Traceback" not in captured.err


def test_mutator_baseline_timeout_is_classified_and_actionable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tmp_path, "calc.py", _SOURCE)
    from catch.mutator.engine import run_mutation

    baseline_timeout = PytestResult(
        execution=ExecutionResult(
            outcome=ExecutionOutcome.TIMEOUT,
            backend="local",
        ),
        report_complete=False,
        error="No valid structured pytest report received",
    )

    def fake_run_pytest(*args: Any, **kwargs: Any) -> PytestResult:
        return baseline_timeout

    monkeypatch.setattr("catch.mutator.engine.run_pytest", fake_run_pytest)
    report = run_mutation(
        LocalBackend(),
        tmp_path,
        files=("calc.py",),
        max_mutants=3,
        max_per_file=2,
        max_files=2,
        timeout_seconds=180.0,
        trusted_local=True,
        python_executable=sys.executable,
    )

    assert report.baseline_ok is False
    assert report.baseline["outcome"] == "timeout"
    assert report.baseline["report_complete"] is False
    assert report.score is None
    assert report.results == ()
    assert report.timeout_seconds == 180.0
    assert report.error == (
        "Mutation baseline timed out after 180 seconds; "
        "increase the timeout with --timeout."
    )
    assert "assertion" not in report.error.lower()
    payload = report.to_dict()
    assert payload["baseline"]["ok"] is False
    assert payload["baseline"]["outcome"] == "timeout"
    assert payload["budget"]["timeout_seconds"] == 180.0


def test_mutator_incomplete_baseline_report_is_rejected_without_mutants(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tmp_path, "calc.py", _SOURCE)
    from catch.mutator.engine import run_mutation

    incomplete = PytestResult(
        execution=ExecutionResult(
            outcome=ExecutionOutcome.SUCCESS,
            exit_code=0,
            backend="local",
        ),
        report_complete=False,
        error="No valid structured pytest report received",
    )

    def fake_run_pytest(*args: Any, **kwargs: Any) -> PytestResult:
        return incomplete

    monkeypatch.setattr("catch.mutator.engine.run_pytest", fake_run_pytest)
    report = run_mutation(
        LocalBackend(),
        tmp_path,
        files=("calc.py",),
        max_mutants=3,
        max_per_file=2,
        timeout_seconds=60.0,
        trusted_local=True,
        python_executable=sys.executable,
    )

    assert report.baseline_ok is False
    assert report.results == ()
    assert report.score is None
    assert report.baseline["outcome"] == "success"
    assert report.baseline["report_complete"] is False
    assert report.error == (
        "Baseline test run must pass completely before mutation testing"
    )
    assert "timed out" not in report.error.lower()


def test_mutator_genuine_baseline_failure_is_still_rejected(
    tmp_path: Path,
) -> None:
    write(tmp_path, "calc.py", _SOURCE)
    write(
        tmp_path,
        "test_calc.py",
        "from calc import add\n\ndef test_add():\n    assert add(2, 3) == 6\n",
    )
    from catch.mutator.engine import run_mutation

    report = run_mutation(
        LocalBackend(),
        tmp_path,
        files=("calc.py",),
        max_mutants=1,
        timeout_seconds=30.0,
        trusted_local=True,
        python_executable=sys.executable,
        baseline_args=_NO_CACHE,
    )

    assert report.baseline_ok is False
    assert report.results == ()
    assert report.score is None
    assert report.baseline["outcome"] == "failed"
    assert report.baseline["counts"]["failed"] == 1
    assert report.error == (
        "Baseline test run must pass completely before mutation testing"
    )
    assert "timed out" not in report.error.lower()


def test_quickstart_deep_baseline_timeout_reports_actionable_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path)
    baseline_timeout = PytestResult(
        execution=ExecutionResult(
            outcome=ExecutionOutcome.TIMEOUT,
            backend="local",
        ),
        report_complete=False,
        error="No valid structured pytest report received",
    )

    def fake_mutator_pytest(*args: Any, **kwargs: Any) -> PytestResult:
        return baseline_timeout

    monkeypatch.setattr("catch.mutator.engine.run_pytest", fake_mutator_pytest)
    report = run_quickstart(
        LocalBackend(),
        tmp_path,
        options=QuickstartOptions(
            deep=True,
            trusted_local=True,
            pytest_args=_NO_CACHE,
            timeout_seconds=180.0,
            mutation_timeout_seconds=180.0,
        ),
    )

    assert report.exit_code == 4
    assert report.status == "failed"
    assert report.tests.status == "passed"
    assert report.tests.passed == 1
    assert report.mutation.status == "failed"
    assert report.mutation.score is None
    assert "Mutation baseline timed out after 180 seconds" in report.mutation.reason
    assert "--timeout" in report.mutation.reason
    assert "baseline tests failed" not in report.mutation.reason.lower()
    assert report.mutation.report is not None
    assert report.mutation.report["baseline"]["outcome"] == "timeout"
    assert report.mutation.report["baseline"]["ok"] is False
    assert report.mutation.budget["timeout_seconds"] == 180.0
    stage = report.verification.stage("mutation")
    assert stage is not None
    assert stage.status is StageStatus.FAILED
    assert any(
        "Mutation baseline timed out after 180 seconds" in step and "--timeout" in step
        for step in report.next_steps
    )
    assert not any("the baseline tests failed" in step for step in report.next_steps)
    rendered = render_quickstart_text(report)
    assert "Mutation timeout: 180s" in rendered
    assert "Mutation baseline timed out after 180 seconds" in rendered
    assert "Status: FAILED" in rendered


def test_quickstart_deep_reports_real_mutation_baseline_timeout(
    tmp_path: Path,
) -> None:
    _project(tmp_path)
    write(
        tmp_path,
        "test_calc.py",
        "import time\n\nfrom calc import add\n\n"
        "def test_slow_add():\n    time.sleep(2)\n    assert add(2, 3) == 5\n",
    )
    report = run_quickstart(
        LocalBackend(),
        tmp_path,
        options=QuickstartOptions(
            deep=True,
            trusted_local=True,
            pytest_args=_NO_CACHE,
            timeout_seconds=30.0,
            mutation_timeout_seconds=0.5,
        ),
    )

    assert report.exit_code == 4
    assert report.tests.status == "passed"
    assert report.tests.passed == 1
    assert report.mutation.status == "failed"
    assert report.mutation.score is None
    assert report.mutation.report is not None
    assert report.mutation.report["baseline"]["outcome"] == "timeout"
    assert report.mutation.report["baseline"]["ok"] is False
    assert report.mutation.budget["timeout_seconds"] == 0.5
    assert "Mutation baseline timed out after 0.5 seconds" in report.mutation.reason
    assert any(
        "Mutation baseline timed out after 0.5 seconds" in step and "--timeout" in step
        for step in report.next_steps
    )
    assert not any("the baseline tests failed" in step for step in report.next_steps)
    rendered = render_quickstart_text(report)
    assert "Mutation timeout: 0.5s" in rendered
    assert "Status: Failed" in rendered


def test_advanced_commands_keep_independent_timeout_defaults(
    tmp_path: Path,
) -> None:
    parser = build_parser()
    mutate_default = parser.parse_args(["mutate", str(tmp_path)])
    assert mutate_default.timeout == 60.0
    mutate_custom = parser.parse_args(["mutate", str(tmp_path), "--timeout", "45"])
    assert mutate_custom.timeout == 45.0
    verify_default = parser.parse_args(["verify", str(tmp_path)])
    assert verify_default.timeout == 300.0
    assert verify_default.mutation_timeout == 60.0
    verify_custom = parser.parse_args(
        ["verify", str(tmp_path), "--timeout", "100", "--mutation-timeout", "42"]
    )
    assert verify_custom.timeout == 100.0
    assert verify_custom.mutation_timeout == 42.0


def test_quickstart_deep_failed_tests_skip_mutation_and_exit_4(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path, failing=True)

    def forbidden_mutation(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("baseline failure must not start mutation testing")

    monkeypatch.setattr("catch.verify.engine.run_mutation", forbidden_mutation)
    report = run_quickstart(
        LocalBackend(),
        tmp_path,
        options=QuickstartOptions(
            deep=True,
            trusted_local=True,
            pytest_args=_NO_CACHE,
            timeout_seconds=60.0,
        ),
    )

    assert report.exit_code == 4
    assert report.status == "failed"
    assert report.tests.status == "failed"
    assert report.tests.passed == 0
    assert report.tests.failed == 1
    assert report.tests.collection_errors == 0
    assert report.coverage.status == "measured"
    assert report.coverage.percent == 100.0
    assert report.mutation.enabled is True
    assert report.mutation.status == "blocked"
    assert report.mutation.score is None
    assert report.mutation.report is None
    assert report.verification.stage("mutation") is not None
    assert report.verification.stage("mutation").status is StageStatus.SKIPPED
    assert any("Fix the failing tests" in step for step in report.next_steps)
    assert any("baseline tests" in step for step in report.next_steps)

    rendered = render_quickstart_text(report)
    assert "Failure diagnostics:" in rendered
    assert "[assertion-failure] test_calc.py::test_add" in rendered
    assert "[FAIL] test-failures" in rendered
    assert "Status: Blocked" in rendered
    assert "Mutation score: Not available" in rendered
    assert "Status: FAILED" in rendered


def test_quickstart_coverage_unavailable_is_not_fabricated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path)

    class NoCoverageBackend(LocalBackend):
        def execute(self, request: ExecutionRequest) -> ExecutionResult:
            if any("CATCH_QUICKSTART_PROBE_V1" in arg for arg in request.argv):
                return ExecutionResult(
                    outcome=ExecutionOutcome.SUCCESS,
                    exit_code=0,
                    stdout=(
                        'CATCH_QUICKSTART_PROBE_V1:{"pytest": true, '
                        '"coverage": false}\n'
                    ),
                    backend="local",
                )
            return super().execute(request)

    def forbidden_coverage(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("coverage must not run when coverage.py is absent")

    monkeypatch.setattr("catch.verify.engine.run_coverage", forbidden_coverage)
    report = run_quickstart(
        NoCoverageBackend(),
        tmp_path,
        options=QuickstartOptions(
            trusted_local=True,
            pytest_args=_NO_CACHE,
            timeout_seconds=60.0,
        ),
    )

    assert report.exit_code == 4
    assert report.status == "inconclusive"
    assert report.tests.status == "passed"
    assert report.tests.passed == 1
    assert report.tests.coverage_collected is False
    assert report.coverage.status == "not-measured"
    assert report.coverage.percent is None
    assert "coverage.py is not installed" in report.coverage.reason
    assert report.verification.stage("coverage") is None
    assert report.verification.overall is OverallStatus.PASSED
    rendered = render_quickstart_text(report)
    assert "Coverage: Not measured" in rendered
    assert "coverage.py is not installed" in rendered
    assert "Status: INCONCLUSIVE" in rendered
    assert any("Coverage was not measured" in step for step in report.next_steps)
    payload = report.to_dict()
    assert payload["status"] == "inconclusive"
    assert payload["exit_code"] == 4
    assert payload["coverage"]["status"] == "not-measured"
    assert payload["coverage"]["percent"] is None


def test_probe_environment_reports_backend_and_probe_failures(
    tmp_path: Path,
) -> None:
    class Backend:
        def __init__(self, result: ExecutionResult | Exception) -> None:
            self.name = "mock"
            self.result = result
            self.requests: list[ExecutionRequest] = []

        def is_available(self) -> bool:
            return True

        def execute(self, request: ExecutionRequest) -> ExecutionResult:
            self.requests.append(request)
            if isinstance(self.result, Exception):
                raise self.result
            return self.result

    unavailable = Backend(
        ExecutionResult(
            outcome=ExecutionOutcome.BACKEND_UNAVAILABLE,
            backend="mock",
            stderr="Docker engine unavailable.",
        )
    )
    probe = probe_environment(unavailable, tmp_path, python_executable="python")
    assert probe.attempted is True
    assert probe.executed is False
    assert probe.pytest_available is None
    assert probe.coverage_available is None
    assert "Docker engine unavailable" in probe.error
    request = unavailable.requests[0]
    assert request.argv[1:] == ("-I", "-c", request.argv[3])
    assert request.budget.timeout_seconds <= 30.0

    malformed = Backend(
        ExecutionResult(
            outcome=ExecutionOutcome.SUCCESS,
            exit_code=0,
            stdout="not a probe report\n",
            backend="mock",
        )
    )
    probe = probe_environment(malformed, tmp_path, python_executable="python")
    assert probe.attempted is True
    assert probe.executed is False
    assert probe.pytest_available is None
    assert probe.error

    truncated = Backend(
        ExecutionResult(
            outcome=ExecutionOutcome.SUCCESS,
            exit_code=0,
            stdout=('CATCH_QUICKSTART_PROBE_V1:{"pytest": true, "coverage": true}\n'),
            backend="mock",
            output_truncated=True,
        )
    )
    probe = probe_environment(truncated, tmp_path, python_executable="python")
    assert probe.executed is False
    assert "truncated" in probe.error

    crashed = Backend(RuntimeError("driver exploded"))
    probe = probe_environment(crashed, tmp_path, python_executable="python")
    assert probe.attempted is True
    assert probe.executed is False
    assert "RuntimeError" in probe.error


def test_quickstart_unavailable_backend_is_explicit_infrastructure_error(
    tmp_path: Path,
) -> None:
    _project(tmp_path)

    class UnavailableBackend:
        name = "docker"

        def __init__(self) -> None:
            self.calls = 0

        def is_available(self) -> bool:
            return False

        def execute(self, request: ExecutionRequest) -> ExecutionResult:
            self.calls += 1
            return ExecutionResult(
                outcome=ExecutionOutcome.BACKEND_UNAVAILABLE,
                backend="docker",
                stderr="Docker engine unavailable.",
            )

    backend = UnavailableBackend()
    report = run_quickstart(
        backend,  # type: ignore[arg-type]
        tmp_path,
        options=QuickstartOptions(pytest_args=_NO_CACHE, timeout_seconds=60.0),
    )

    assert report.exit_code == 5
    assert report.status == "infrastructure-error"
    assert report.backend == "docker"
    assert backend.calls == 2
    assert report.analysis.status == "passed"
    assert report.tests.status == "infrastructure-error"
    assert report.coverage.status == "not-measured"
    assert report.coverage.percent is None
    assert "probe failed" in report.coverage.reason
    assert "Docker engine unavailable" in report.coverage.reason
    assert report.mutation.status == "skipped"
    assert report.mutation.enabled is False
    assert any("--backend local --trust-local" in step for step in report.next_steps)
    rendered = render_quickstart_text(report)
    assert "Coverage: Not measured" in rendered
    assert "Status: Unavailable" in rendered
    assert "Status: INFRASTRUCTURE-ERROR" in rendered
    payload = report.to_dict()
    assert payload["exit_code"] == 5
    assert payload["status"] == "infrastructure-error"


def test_cli_defaults_to_docker_and_never_falls_back_to_local(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _project(tmp_path)
    created: list[str] = []

    class StubDockerBackend:
        name = "docker"

        def __init__(self, image: str) -> None:
            self.image = image
            created.append(image)

        def is_available(self) -> bool:
            return False

        def execute(self, request: ExecutionRequest) -> ExecutionResult:
            return ExecutionResult(
                outcome=ExecutionOutcome.BACKEND_UNAVAILABLE,
                backend="docker",
                stderr="Docker engine unavailable.",
            )

    def forbidden_local(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("default backend must not fall back to local")

    monkeypatch.setattr(
        "catch.runtime.backends.docker.DockerBackend", StubDockerBackend
    )
    monkeypatch.setattr("catch.runtime.backends.local.LocalBackend", forbidden_local)
    code = main([str(tmp_path), "--format", "json"])
    captured = capsys.readouterr()
    assert code == 5
    assert captured.err == ""
    assert created == ["catch-pytest:3.12"]
    payload = json.loads(captured.out)
    assert payload["backend"] == "docker"
    assert payload["status"] == "infrastructure-error"
    assert payload["exit_code"] == 5
    assert payload["tests"]["status"] == "infrastructure-error"
    assert payload["coverage"]["status"] == "not-measured"
    assert payload["mutation"]["status"] == "skipped"


def test_cli_local_requires_trust_and_validates_options(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _project(tmp_path)
    code = main([str(tmp_path), "--backend", "local"])
    captured = capsys.readouterr()
    assert code == 2
    assert captured.out == ""
    assert "--trust-local" in captured.err

    code = main(
        [
            str(tmp_path),
            "--backend",
            "local",
            "--trust-local",
            "--timeout",
            "0",
        ]
    )
    captured = capsys.readouterr()
    assert code == 2
    assert captured.out == ""
    assert "timeout" in captured.err
    assert "Traceback" not in captured.err


def test_cli_quickstart_absolute_path_with_spaces_json(tmp_path: Path) -> None:
    root = tmp_path / "Path With Spaces" / "Project"
    _project(root)
    result = _run_cli(
        str(root),
        "--backend",
        "local",
        "--trust-local",
        "--pytest-arg=-p",
        "--pytest-arg=no:cacheprovider",
        "--format",
        "json",
    )
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    payload = json.loads(result.stdout)
    assert payload["project"] == "Project"
    assert payload["mode"] == "standard"
    assert payload["backend"] == "local"
    assert payload["status"] == "passed"
    assert payload["tests"]["passed"] == 1
    assert payload["mutation"]["status"] == "skipped"


def test_cli_quickstart_dot_and_relative_path_text(tmp_path: Path) -> None:
    root = tmp_path / "some-project"
    _project(root)
    dot = _run_cli(
        ".",
        "--backend",
        "local",
        "--trust-local",
        "--pytest-arg=-p",
        "--pytest-arg=no:cacheprovider",
        cwd=root,
    )
    assert dot.returncode == 0, dot.stderr
    assert dot.stdout.startswith("CATCH - Project Health Check")
    assert "Project: some-project" in dot.stdout
    assert "Status: PASSED" in dot.stdout

    relative = _run_cli(
        "./some-project",
        "--backend",
        "local",
        "--trust-local",
        "--pytest-arg=-p",
        "--pytest-arg=no:cacheprovider",
        cwd=tmp_path,
    )
    assert relative.returncode == 0, relative.stderr
    assert "Project: some-project" in relative.stdout
    assert "Coverage: Not measured" not in relative.stdout


def test_quickstart_invalid_paths_config_and_options(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    missing = tmp_path / "missing-project"
    code = main([str(missing)])
    captured = capsys.readouterr()
    assert code == 3
    assert captured.out == ""
    assert "does not exist" in captured.err

    file_path = write(tmp_path, "file.txt", "not a directory\n")
    code = main([str(file_path)])
    captured = capsys.readouterr()
    assert code == 3
    assert "not a directory" in captured.err

    _project(tmp_path)
    with pytest.raises(InvalidRepositoryError) as error:
        run_quickstart(
            LocalBackend(),
            missing,
            options=QuickstartOptions(trusted_local=True),
        )
    assert error.value.reason is InvalidPathReason.NOT_FOUND

    with pytest.raises(ValueError, match="trust-local"):
        run_quickstart(
            LocalBackend(),
            tmp_path,
            options=QuickstartOptions(pytest_args=_NO_CACHE),
        )

    write(tmp_path, "catch.toml", "unknown_setting = true\n")
    code = main([str(tmp_path), "--backend", "local", "--trust-local"])
    captured = capsys.readouterr()
    assert code == 2
    assert captured.out == ""
    assert "unknown settings" in captured.err

    for kwargs in (
        {"deep": "yes"},
        {"trusted_local": 1},
        {"timeout_seconds": 0},
        {"timeout_seconds": -1},
        {"timeout_seconds": float("nan")},
        {"timeout_seconds": float("inf")},
        {"timeout_seconds": True},
        {"python_executable": ""},
        {"python_executable": "bad\x00python"},
        {"pytest_args": ("bad\x00arg",)},
    ):
        with pytest.raises(ValueError):
            QuickstartOptions(**kwargs)  # type: ignore[arg-type]


def test_quickstart_analysis_diagnostics_fail_and_do_not_measure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tmp_path, "calc.py", "def broken(:\n")
    write(tmp_path, "test_calc.py", _PASSING_TEST)

    def forbidden_mutation(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("analysis failure must skip mutation testing")

    monkeypatch.setattr("catch.verify.engine.run_mutation", forbidden_mutation)
    report = run_quickstart(
        LocalBackend(),
        tmp_path,
        options=QuickstartOptions(
            deep=True,
            trusted_local=True,
            pytest_args=_NO_CACHE,
            timeout_seconds=60.0,
        ),
    )

    assert report.exit_code == 4
    assert report.status == "failed"
    assert report.analysis.status == "failed"
    assert report.analysis.diagnostics_total == 1
    assert len(report.analysis.diagnostics) == 1
    diagnostic = report.analysis.diagnostics[0]
    assert diagnostic["category"] == "syntax-error"
    assert diagnostic["path"] == "calc.py"
    assert report.tests.status == "skipped"
    assert report.tests.test_files == ("test_calc.py",)
    assert report.coverage.status == "not-measured"
    assert report.coverage.percent is None
    assert "analysis did not pass" in report.coverage.reason
    assert report.mutation.enabled is True
    assert report.mutation.status == "blocked"
    assert report.mutation.report is None
    assert any("Fix the static analysis diagnostics" in s for s in report.next_steps)
    rendered = render_quickstart_text(report)
    assert "  [syntax-error] calc.py:1:12:" in rendered
    assert "Coverage: Not measured" in rendered
    assert "Status: Failed" in rendered
    assert "Status: FAILED" in rendered
    payload = report.to_dict()
    assert payload["analysis"]["diagnostics"][0]["category"] == "syntax-error"
    assert payload["coverage"]["percent"] is None


def test_quickstart_no_tests_is_never_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path, tests=False)

    def forbidden_mutation(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("no tests must skip mutation testing")

    monkeypatch.setattr("catch.verify.engine.run_mutation", forbidden_mutation)
    report = run_quickstart(
        LocalBackend(),
        tmp_path,
        options=QuickstartOptions(
            deep=True,
            trusted_local=True,
            pytest_args=_NO_CACHE,
            timeout_seconds=60.0,
        ),
    )

    assert report.exit_code == 4
    assert report.status == "failed"
    assert report.analysis.status == "passed"
    assert report.tests.status == "skipped"
    assert report.tests.test_files == ()
    assert report.coverage.status == "not-measured"
    assert report.coverage.percent is None
    assert "no test files were discovered" in report.coverage.reason
    assert report.mutation.status == "blocked"
    assert any("No tests were discovered" in s for s in report.next_steps)
    rendered = render_quickstart_text(report)
    assert "Coverage: Not measured" in rendered
    assert "Status: FAILED" in rendered


def test_quickstart_forwards_pytest_arguments(tmp_path: Path) -> None:
    write(tmp_path, "calc.py", _SOURCE)
    write(
        tmp_path,
        "test_calc.py",
        _PASSING_TEST + "\ndef test_fails_but_is_filtered_out():\n    assert False\n",
    )
    report = run_quickstart(
        LocalBackend(),
        tmp_path,
        options=QuickstartOptions(
            trusted_local=True,
            pytest_args=("-k", "test_add", *_NO_CACHE),
            timeout_seconds=60.0,
        ),
    )
    assert report.exit_code == 0
    assert report.tests.status == "passed"
    assert report.tests.passed == 1
    assert report.tests.failed == 0


def test_quickstart_collection_errors_fail_with_diagnostics(
    tmp_path: Path,
) -> None:
    write(tmp_path, "calc.py", _SOURCE)
    write(tmp_path, "test_broken.py", "import module_that_does_not_exist\n")
    report = run_quickstart(
        LocalBackend(),
        tmp_path,
        options=QuickstartOptions(
            trusted_local=True,
            pytest_args=_NO_CACHE,
            timeout_seconds=60.0,
        ),
    )
    assert report.exit_code == 4
    assert report.status == "failed"
    assert report.tests.status == "failed"
    assert report.tests.errors == 1
    assert report.tests.collection_errors == 1
    assert report.tests.report_complete is True
    gate = next(
        gate for gate in report.verification.gates if gate.name == "collection-errors"
    )
    assert gate.passed is False
    assert gate.observed == 1
    rendered = render_quickstart_text(report)
    assert "Collection errors: 1" in rendered
    assert "[FAIL] collection-errors" in rendered


def test_quickstart_honors_project_config_discovery(tmp_path: Path) -> None:
    _project(tmp_path)
    write(tmp_path, "ignored_big.py", "# valid Python, larger than the limit\n" * 4)
    write(
        tmp_path,
        "catch.toml",
        'ignored_files = ["ignored_big.py"]\nmax_file_bytes = 100\n',
    )
    report = run_quickstart(
        LocalBackend(),
        tmp_path,
        options=QuickstartOptions(
            trusted_local=True,
            pytest_args=_NO_CACHE,
            timeout_seconds=60.0,
        ),
    )
    assert report.exit_code == 0
    assert report.status == "passed"
    assert report.analysis.files_total == 2
    assert report.analysis.files_test == 1
    assert report.analysis.diagnostics_total == 0
    assert report.tests.test_files == ("test_calc.py",)
    assert report.tests.passed == 1


def test_new_verify_options_are_validated_without_changing_defaults(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    defaults = VerifyOptions()
    assert defaults.mutation_max_mutants == 10
    assert defaults.mutation_max_per_file == 10
    assert defaults.mutation_max_files == 50
    assert defaults.mutation_files is None
    assert defaults.discovery_options is None
    assert defaults.precomputed_analysis is None
    for kwargs in (
        {"mutation_max_per_file": 0},
        {"mutation_max_files": 0},
        {"mutation_max_per_file": -1},
        {"mutation_max_files": True},
        {"mutation_max_mutants": 1.5},
    ):
        with pytest.raises(ValueError):
            VerifyOptions(**kwargs)  # type: ignore[arg-type]

    _project(tmp_path)
    code = main(
        [
            str(tmp_path),
            "--backend",
            "local",
            "--trust-local",
            "--pytest-arg=-p",
            "--pytest-arg=no:cacheprovider",
        ]
    )
    captured = capsys.readouterr()
    assert code == 0
    assert "Status: PASSED" in captured.out
    assert captured.err == ""


def test_rendered_quickstart_escapes_control_characters() -> None:
    verification = VerificationReport(
        root=".",
        backend="local",
        overall=OverallStatus.FAILED,
        stages=(
            StageResult("analysis", StageStatus.PASSED, "ok\x1b[2J", {}),
            StageResult(
                "diagnostics",
                StageStatus.PASSED,
                "diagnostics",
                {
                    "report": {
                        "items": [
                            {
                                "category": "failure\x1b",
                                "test_id": "test\x1b[31m",
                                "exception_type": "Error\x1b",
                                "location": "test.py\x1b",
                            }
                        ]
                    }
                },
            ),
        ),
        gates=(
            GateOutcome(
                "gate\x1b",
                False,
                "bad\x1b[31m",
                observed="\x1b",
                threshold=0,
            ),
        ),
    )
    report = QuickstartReport(
        project="project\x1b]0;title\x07",
        mode="deep",
        backend="local",
        python_executable="python",
        verification=verification,
        analysis=AnalysisSummary(
            status="failed",
            summary="bad\x1b",
            error="analysis\x1b",
            files_total=1,
            files_source=1,
            diagnostics_total=1,
            diagnostics=(
                {
                    "category": "syntax-error",
                    "path": "evil\x1b.py",
                    "line": 1,
                    "column": 1,
                    "message": "bad\x1b[2J",
                },
            ),
        ),
        tests=QuickstartTestsSummary(
            status="failed",
            summary="failed\x1b",
            error="error\x1b",
            passed=1,
            failed=1,
            test_files=("test\x1b.py",),
        ),
        coverage=CoverageSummary(status="not-measured", reason="missing\x1b[31m"),
        mutation=MutationSummary(
            enabled=True,
            status="blocked",
            reason="blocked\x1b",
            error="mutation\x1b",
        ),
        next_steps=("do something\x1b[31m",),
    )
    rendered = render_quickstart_text(report)
    assert "\x1b" not in rendered
    assert "\x07" not in rendered
    assert "\\x1b" in rendered
    assert "\\x07" in rendered
    assert "evil\\x1b.py" in rendered


def test_cli_help_preserves_advanced_commands_and_describes_quickstart() -> None:
    top_help = _run_cli("--help")
    assert top_help.returncode == 0
    assert "Quick start:" in top_help.stdout
    for command in (
        "analyze",
        "metrics",
        "run",
        "select",
        "forge",
        "sentinel",
        "mutate",
        "ai",
        "verify",
        "report",
    ):
        assert command in top_help.stdout

    quick_help = _run_cli(".", "--help")
    assert quick_help.returncode == 0
    assert "usage: catch PATH [options]" in quick_help.stdout
    for option in (
        "--deep",
        "--format",
        "--backend",
        "--trust-local",
        "--python",
        "--pytest-arg",
        "--timeout",
    ):
        assert option in quick_help.stdout


def test_console_script_quickstart_smoke(tmp_path: Path) -> None:
    _project(tmp_path)
    executable = Path(sysconfig.get_path("scripts")) / (
        "catch.exe" if sys.platform == "win32" else "catch"
    )
    assert executable.is_file(), "install the package before running tests"
    result = subprocess.run(
        [
            str(executable),
            str(tmp_path),
            "--backend",
            "local",
            "--trust-local",
            "--format",
            "json",
            "--pytest-arg=-p",
            "--pytest-arg=no:cacheprovider",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    payload = json.loads(result.stdout)
    assert payload["schema_version"] == QUICKSTART_SCHEMA_VERSION
    assert payload["status"] == "passed"
    assert payload["exit_code"] == 0
