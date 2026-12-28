"""Phase 9 Verify tests: staged orchestration, dependencies and quality gates."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from catch.intelligence import (
    AIRequest,
    AIResponse,
    FakeProvider,
    ProviderUnavailableError,
)
from catch.report import html_report, validate_report
from catch.runtime.backends.local import LocalBackend
from catch.sentinel import FailureCategory
from catch.verify import (
    VERIFY_SCHEMA_VERSION,
    OverallStatus,
    StageStatus,
    VerifyOptions,
    run_verification,
)
from conftest import write

_NO_CACHE = ("-p", "no:cacheprovider")


def _project(
    root: Path, *, failing: bool = False, partial_coverage: bool = True
) -> None:
    extra = (
        "def unused(value: int) -> int:\n"
        "    if value > 0:\n"
        "        return value\n"
        "    return -value\n"
        if partial_coverage
        else ""
    )
    write(
        root,
        "calc.py",
        "def add(a: int, b: int) -> int:\n    return a + b\n\n" + extra,
    )
    expectation = "== 5" if not failing else "== 6"
    write(
        root,
        "test_calc.py",
        "from calc import add\n\n"
        "def test_add():\n"
        f"    assert add(2, 3) {expectation}\n",
    )


def _options(**overrides: Any) -> VerifyOptions:
    defaults: dict[str, Any] = {
        "pytest_args": _NO_CACHE,
        "trusted_local": True,
        "python_executable": sys.executable,
    }
    defaults.update(overrides)
    return VerifyOptions(**defaults)


def _stage(report: Any, name: str) -> Any:
    stage = report.stage(name)
    assert stage is not None, name
    return stage


def test_default_verification_passes_and_produces_dashboard_ready_report(
    tmp_path: Path,
) -> None:
    _project(tmp_path)
    report = run_verification(LocalBackend(), tmp_path, options=_options())
    assert report.overall is OverallStatus.PASSED
    assert report.complete
    assert report.ok
    assert [stage.name for stage in report.stages] == [
        "analysis",
        "discovery",
        "execution",
        "diagnostics",
    ]
    assert _stage(report, "analysis").status is StageStatus.PASSED
    assert _stage(report, "discovery").status is StageStatus.PASSED
    assert _stage(report, "discovery").data["test_files"] == ["test_calc.py"]
    execution = _stage(report, "execution")
    assert execution.status is StageStatus.PASSED
    assert execution.data["counts"] == {
        "error": 0,
        "failed": 0,
        "passed": 1,
        "skipped": 0,
        "xfail": 0,
        "xpass": 0,
    }
    assert execution.data["collection_errors"] == 0
    assert _stage(report, "diagnostics").status is StageStatus.PASSED
    gate_map = {gate.name: gate for gate in report.gates}
    assert gate_map["test-failures"].passed
    assert gate_map["test-failures"].observed == 0
    assert gate_map["collection-errors"].passed
    assert gate_map["completion"].passed
    assert gate_map["infrastructure"].passed
    payload = report.to_dict()
    assert payload["schema_version"] == VERIFY_SCHEMA_VERSION
    assert payload["overall"] == "passed"
    assert payload["stage_counts"]["passed"] == 4
    assert json.loads(json.dumps(payload, sort_keys=True)) == payload
    assert validate_report(payload) == payload
    rendered = html_report(payload)
    for expected in ("Overall: passed", "test-failures", "analysis", "diagnostics"):
        assert expected in rendered
    assert any("advisory" in note.lower() for note in report.notes)


def test_failing_tests_fail_verification_and_feed_sentinel_diagnostics(
    tmp_path: Path,
) -> None:
    _project(tmp_path, failing=True)
    report = run_verification(LocalBackend(), tmp_path, options=_options())
    assert report.overall is OverallStatus.FAILED
    execution = _stage(report, "execution")
    assert execution.status is StageStatus.FAILED
    assert execution.data["counts"]["failed"] == 1
    diagnostics = _stage(report, "diagnostics")
    assert diagnostics.status is StageStatus.PASSED
    items = diagnostics.data["report"]["items"]
    assert len(items) == 1
    assert items[0]["category"] == FailureCategory.ASSERTION_FAILURE.value
    assert items[0]["test_id"].endswith("test_add")
    assert items[0]["observed"]
    assert items[0]["inferred"]
    gates = {gate.name: gate for gate in report.gates}
    assert gate_map_passed(gates, "test-failures") is False
    assert gates["test-failures"].observed == 1
    assert gates["completion"].passed is True

    tolerated = run_verification(
        LocalBackend(),
        tmp_path,
        options=_options(max_test_failures=1),
    )
    assert _stage(tolerated, "execution").status is StageStatus.FAILED
    gate = next(gate for gate in tolerated.gates if gate.name == "test-failures")
    assert gate.passed is True
    # A failed execution stage is still a failed verification even when the
    # configured threshold tolerates the recorded failure count.
    assert tolerated.overall is OverallStatus.FAILED


def gate_map_passed(gates: dict[str, Any], name: str) -> bool:
    passed: bool = gates[name].passed
    return passed


def test_analysis_failures_skip_dependent_stages_and_gate_completion(
    tmp_path: Path,
) -> None:
    _project(tmp_path)
    write(tmp_path, "broken.py", "def broken(:\n")
    report = run_verification(LocalBackend(), tmp_path, options=_options())
    analysis = _stage(report, "analysis")
    assert analysis.status is StageStatus.FAILED
    assert analysis.data["diagnostics"] >= 1
    for name in ("discovery", "execution"):
        stage = _stage(report, name)
        assert stage.status is StageStatus.SKIPPED
        assert "dependency" in stage.summary
    diagnostics = _stage(report, "diagnostics")
    assert diagnostics.status is StageStatus.SKIPPED
    assert "require execution evidence" in diagnostics.summary

    relaxed = run_verification(
        LocalBackend(),
        tmp_path,
        options=_options(
            require_complete=False,
            enable_discovery=False,
            enable_execution=False,
            enable_diagnostics=False,
        ),
    )
    assert _stage(relaxed, "analysis").status is StageStatus.FAILED
    assert relaxed.overall is OverallStatus.FAILED
    assert all(gate.name != "completion" for gate in relaxed.gates)


def test_argument_dependencies_skip_downstream_stages_and_are_inconclusive(
    tmp_path: Path,
) -> None:
    _project(tmp_path)
    report = run_verification(
        LocalBackend(),
        tmp_path,
        options=_options(
            enable_analysis=False,
            enable_discovery=True,
            enable_execution=True,
            enable_diagnostics=True,
        ),
    )
    assert report.stage("analysis") is None
    discovery = _stage(report, "discovery")
    assert discovery.status is StageStatus.SKIPPED
    assert "requires the analysis stage" in discovery.summary
    execution = _stage(report, "execution")
    assert execution.status is StageStatus.SKIPPED
    assert "discovery" in execution.summary
    assert _stage(report, "diagnostics").status is StageStatus.SKIPPED
    gates = {gate.name: gate for gate in report.gates}
    assert gates["test-failures"].passed is False
    assert gates["collection-errors"].passed is False
    assert gates["completion"].passed is False
    assert report.overall in (OverallStatus.FAILED, OverallStatus.INCONCLUSIVE)

    relaxed = run_verification(
        LocalBackend(),
        tmp_path,
        options=_options(
            enable_analysis=False,
            enable_discovery=False,
            enable_execution=False,
            enable_diagnostics=False,
            require_complete=True,
        ),
    )
    assert relaxed.stages == ()
    assert relaxed.overall is OverallStatus.FAILED
    completion = next(gate for gate in relaxed.gates if gate.name == "completion")
    assert completion.passed is False
    assert "no verification stages were enabled" in completion.message.lower()


def test_no_test_files_is_inconclusive_or_failed_without_fabricated_pass(
    tmp_path: Path,
) -> None:
    write(tmp_path, "calc.py", "def add(a, b):\n    return a + b\n")
    report = run_verification(LocalBackend(), tmp_path, options=_options())
    discovery = _stage(report, "discovery")
    assert discovery.status is StageStatus.INCONCLUSIVE
    assert "no test files" in discovery.summary
    assert _stage(report, "execution").status is StageStatus.SKIPPED
    assert _stage(report, "diagnostics").status is StageStatus.SKIPPED
    completion = next(gate for gate in report.gates if gate.name == "completion")
    assert completion.passed is False
    assert "discovery" in completion.observed
    assert report.overall is OverallStatus.FAILED


def test_coverage_stage_reports_real_percent_and_enforces_gate(tmp_path: Path) -> None:
    _project(tmp_path)
    report = run_verification(
        LocalBackend(),
        tmp_path,
        options=_options(enable_coverage=True, source="calc.py", min_coverage=0.0),
    )
    coverage = _stage(report, "coverage")
    assert coverage.status is StageStatus.PASSED
    assert coverage.data["percent"] is not None
    assert 0.0 < coverage.data["percent"] < 100.0
    assert [entry["path"] for entry in coverage.data["files"]] == ["calc.py"]
    assert coverage.data["test_files"]
    gate = next(gate for gate in report.gates if gate.name == "coverage")
    assert gate.passed is True
    assert gate.observed == coverage.data["percent"]
    assert report.overall is OverallStatus.PASSED

    strict = run_verification(
        LocalBackend(),
        tmp_path,
        options=_options(enable_coverage=True, source="calc.py", min_coverage=99.9),
    )
    strict_gate = next(gate for gate in strict.gates if gate.name == "coverage")
    assert strict_gate.passed is False
    assert strict_gate.observed == coverage.data["percent"]
    assert strict.overall is OverallStatus.FAILED
    assert "minimum 99.9%" in strict_gate.message


def test_coverage_gate_uses_default_production_scope_not_test_inflation(
    tmp_path: Path,
) -> None:
    _project(tmp_path, partial_coverage=True)
    write(
        tmp_path,
        "test_calc.py",
        "from calc import add\n"
        "\n"
        "def test_add():\n"
        "    assert add(2, 3) == 5\n"
        "    assert add(-1, 1) == 0\n"
        "    assert add(0, 0) == 0\n"
        "    assert add(10, 20) == 30\n"
        "    assert add(4, 5) == 9\n",
    )
    report = run_verification(
        LocalBackend(),
        tmp_path,
        options=_options(enable_coverage=True, min_coverage=90.0),
    )
    coverage = _stage(report, "coverage")
    assert coverage.status is StageStatus.PASSED
    paths = [entry["path"] for entry in coverage.data["files"]]
    assert paths == ["calc.py"]
    assert coverage.data["sources"] == ["calc.py"]
    assert 0.0 < coverage.data["percent"] < 90.0
    gate = next(gate for gate in report.gates if gate.name == "coverage")
    assert gate.passed is False
    assert gate.observed == coverage.data["percent"]
    assert report.overall is OverallStatus.FAILED


def test_mutation_stage_runs_bounded_mutants_and_enforces_gate(tmp_path: Path) -> None:
    _project(tmp_path, partial_coverage=False)
    report = run_verification(
        LocalBackend(),
        tmp_path,
        options=_options(
            enable_mutation=True,
            mutation_max_mutants=1,
            mutation_timeout_seconds=30.0,
            min_mutation_score=100.0,
        ),
    )
    mutation = _stage(report, "mutation")
    assert mutation.status is StageStatus.PASSED
    assert mutation.data["score"] == 100.0
    assert mutation.data["counts"]["killed"] == 1
    assert mutation.data["original_preserved"] is True
    assert mutation.data["workspace_cleaned"] is True
    assert mutation.data["baseline"]["ok"] is True
    assert len(mutation.data["results"]) == 3
    statuses = [result["status"] for result in mutation.data["results"]]
    assert statuses.count("killed") == 1
    assert statuses.count("skipped") == 2
    gate = next(gate for gate in report.gates if gate.name == "mutation-score")
    assert gate.passed is True
    assert gate.observed == 100.0
    assert report.overall is OverallStatus.PASSED

    write(
        tmp_path,
        "test_calc.py",
        "from calc import add\n\ndef test_add():\n    assert add(0, 0) == 0\n",
    )
    weak = run_verification(
        LocalBackend(),
        tmp_path,
        options=_options(
            enable_mutation=True,
            mutation_max_mutants=2,
            mutation_timeout_seconds=30.0,
            min_mutation_score=80.0,
        ),
    )
    weak_stage = _stage(weak, "mutation")
    assert weak_stage.status is StageStatus.PASSED
    assert weak_stage.data["score"] == 50.0
    weak_gate = next(gate for gate in weak.gates if gate.name == "mutation-score")
    assert weak_gate.passed is False
    assert weak_gate.observed == 50.0
    assert weak.overall is OverallStatus.FAILED


def test_coverage_and_mutation_extras_are_not_faked_without_execution(
    tmp_path: Path,
) -> None:
    _project(tmp_path)
    report = run_verification(
        LocalBackend(),
        tmp_path,
        options=_options(
            enable_execution=False,
            enable_coverage=True,
            enable_mutation=True,
            require_complete=False,
        ),
    )
    assert _stage(report, "coverage").status is StageStatus.SKIPPED
    assert _stage(report, "mutation").status is StageStatus.SKIPPED
    assert all(gate.name not in ("coverage", "mutation-score") for gate in report.gates)
    assert report.overall is OverallStatus.INCONCLUSIVE


def test_generated_tests_stage_validates_real_generated_files(tmp_path: Path) -> None:
    write(tmp_path, "calc.py", "def add(a: int, b: int) -> int:\n    return a + b\n")
    write(
        tmp_path,
        "tests/generated/test_calc_generated.py",
        "def test_generated_add():\n    assert True\n",
    )
    report = run_verification(
        LocalBackend(),
        tmp_path,
        options=_options(
            enable_generated_tests=True,
            generated_tests=("tests/generated/test_calc_generated.py",),
        ),
    )
    generated = _stage(report, "generated-tests")
    assert generated.status is StageStatus.PASSED
    assert generated.data["files"] == ["tests/generated/test_calc_generated.py"]
    assert generated.data["counts"]["passed"] >= 1
    assert report.overall is OverallStatus.PASSED

    missing = run_verification(
        LocalBackend(),
        tmp_path,
        options=_options(
            enable_generated_tests=True,
            generated_tests=("tests/generated/missing.py",),
        ),
    )
    missing_stage = _stage(missing, "generated-tests")
    assert missing_stage.status is StageStatus.FAILED
    assert missing_stage.data["missing"] == ["tests/generated/missing.py"]
    assert missing.overall is OverallStatus.FAILED

    none_supplied = run_verification(
        LocalBackend(),
        tmp_path,
        options=_options(enable_generated_tests=True),
    )
    assert _stage(none_supplied, "generated-tests").status is StageStatus.SKIPPED
    assert none_supplied.overall is OverallStatus.FAILED


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def _git_repo(root: Path) -> None:
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "core.autocrlf", "false")
    _git(root, "add", ".")
    _git(root, "commit", "-qm", "initial")


def test_selection_stage_in_git_repo_uses_fail_closed_full_suite(
    tmp_path: Path,
) -> None:
    _project(tmp_path)
    _git_repo(tmp_path)
    report = run_verification(
        LocalBackend(),
        tmp_path,
        options=_options(enable_selection=True, selection_mode="conservative"),
    )
    selection = _stage(report, "selection")
    assert selection.status is StageStatus.PASSED
    assert selection.data["evidence_status"] == "unavailable"
    assert selection.data["decision"]["selection"]["fallback_full_suite"] is True
    assert selection.data["decision"]["selection"]["reasons"]
    assert _stage(report, "execution").data["counts"]["passed"] == 1
    assert report.overall is OverallStatus.PASSED

    bad_base = run_verification(
        LocalBackend(),
        tmp_path,
        options=_options(enable_selection=True, base="--evil"),
    )
    bad_stage = _stage(bad_base, "selection")
    assert bad_stage.status is StageStatus.FAILED
    assert "Invalid base revision" in bad_stage.error
    assert bad_base.overall is OverallStatus.FAILED


def test_selection_without_git_is_an_infrastructure_error_not_a_hidden_pass(
    tmp_path: Path,
) -> None:
    _project(tmp_path)
    report = run_verification(
        LocalBackend(),
        tmp_path,
        options=_options(enable_selection=True),
    )
    selection = _stage(report, "selection")
    assert selection.status is StageStatus.INFRASTRUCTURE_ERROR
    assert "git" in selection.error.lower()
    assert report.overall is OverallStatus.INFRASTRUCTURE_ERROR
    infrastructure_gate = next(
        gate for gate in report.gates if gate.name == "infrastructure"
    )
    assert infrastructure_gate.passed is False
    assert "selection" in infrastructure_gate.observed

    relaxed = run_verification(
        LocalBackend(),
        tmp_path,
        options=_options(enable_selection=True, fail_on_infrastructure=False),
    )
    assert _stage(relaxed, "selection").status is StageStatus.INFRASTRUCTURE_ERROR
    assert relaxed.overall is OverallStatus.INFRASTRUCTURE_ERROR
    completion = next(gate for gate in relaxed.gates if gate.name == "completion")
    assert completion.passed is False
    assert "selection" in completion.observed


def test_ai_stage_is_advisory_unverified_and_never_changes_overall(
    tmp_path: Path,
) -> None:
    _project(tmp_path)
    provider = FakeProvider()
    report = run_verification(
        LocalBackend(),
        tmp_path,
        options=_options(enable_ai=True, ai_provider=provider),
    )
    assert report.overall is OverallStatus.PASSED
    ai = _stage(report, "ai")
    assert ai.status is StageStatus.PASSED
    assert ai.data["status"] == "unverified-suggestion"
    assert ai.data["verified"] is False
    assert "unverified" in ai.summary.lower()
    assert any("advisory" in note.lower() for note in report.notes)
    assert len(provider.requests) == 1
    sent = provider.requests[0]
    assert sent.task == "interpret-verification"
    assert "SOURCE (redacted and bounded)" not in sent.prompt
    assert "def add" not in sent.prompt
    context_text = sent.prompt.split("REPORT CONTEXT (redacted and bounded):\n", 1)[
        1
    ].split("\nCATCH_DATA_END>>>", 1)[0]
    context = json.loads(context_text)
    assert context["overall_before_ai"] == "passed"
    assert context["gates"]

    failed_provider = _FailingProvider()
    failed_ai = run_verification(
        LocalBackend(),
        tmp_path,
        options=_options(enable_ai=True, ai_provider=failed_provider),
    )
    assert _stage(failed_ai, "ai").status is StageStatus.UNSUPPORTED
    assert failed_ai.overall is OverallStatus.PASSED

    no_provider = run_verification(
        LocalBackend(),
        tmp_path,
        options=_options(enable_ai=True),
    )
    assert _stage(no_provider, "ai").status is StageStatus.UNSUPPORTED
    assert no_provider.overall is OverallStatus.PASSED


class _FailingProvider:
    @property
    def name(self) -> str:
        return "fake"

    @property
    def model(self) -> str:
        return "broken"

    def is_available(self) -> bool:
        return True

    def complete(
        self, request: AIRequest, *, timeout_seconds: float = 30.0
    ) -> AIResponse:
        raise ProviderUnavailableError("offline")


def test_verify_rejects_untrusted_local_execution_and_invalid_options(
    tmp_path: Path,
) -> None:
    _project(tmp_path)
    with pytest.raises(ValueError, match="trust-local"):
        run_verification(LocalBackend(), tmp_path)
    with pytest.raises(ValueError):
        VerifyOptions(max_test_failures=-1)
    with pytest.raises(ValueError):
        VerifyOptions(max_collection_errors=-1)
    with pytest.raises(ValueError):
        VerifyOptions(mutation_max_mutants=0)
    with pytest.raises(ValueError):
        VerifyOptions(min_coverage=-0.1)
    with pytest.raises(ValueError):
        VerifyOptions(min_mutation_score=100.1)
    with pytest.raises(ValueError):
        VerifyOptions(selection_mode="unsafe")
    with pytest.raises(ValueError):
        VerifyOptions(pytest_args=("bad\x00arg",))
    with pytest.raises(ValueError):
        VerifyOptions(timeout_seconds=0)
    with pytest.raises(ValueError):
        VerifyOptions(mutation_timeout_seconds=-1)
    with pytest.raises(ValueError):
        VerifyOptions(timeout_seconds=float("nan"))
    with pytest.raises(ValueError):
        VerifyOptions(ai_timeout_seconds=float("inf"))
    for bad_source in ("", "../outside", "/etc", "C:outside", "pkg/../../outside"):
        with pytest.raises(ValueError, match="Coverage source"):
            VerifyOptions(source=bad_source)
    for bad_path in (
        "../test.py",
        "/etc/passwd",
        "tests\\test.py",
        "C:test.py",
        "tests//a.py",
    ):
        with pytest.raises(ValueError):
            VerifyOptions(generated_tests=(bad_path,))


def test_xfail_and_nonstrict_xpass_pass_verification_with_coverage(
    tmp_path: Path,
) -> None:
    write(tmp_path, "app.py", "def value():\n    return 1\n")
    write(
        tmp_path,
        "test_outcomes.py",
        "import pytest\n"
        "from app import value\n"
        "@pytest.mark.xfail(reason='expected')\n"
        "def test_xfail(): assert value() == 2\n"
        "@pytest.mark.xfail(reason='unexpected pass')\n"
        "def test_xpass(): assert value() == 1\n"
        "def test_pass(): assert value() == 1\n",
    )

    report = run_verification(
        LocalBackend(),
        tmp_path,
        options=_options(enable_coverage=True, source="app.py"),
    )

    assert report.overall is OverallStatus.PASSED
    assert report.complete
    execution = _stage(report, "execution")
    assert execution.status is StageStatus.PASSED
    assert execution.data["counts"] == {
        "passed": 1,
        "failed": 0,
        "skipped": 0,
        "error": 0,
        "xfail": 1,
        "xpass": 1,
    }
    gates = {gate.name: gate for gate in report.gates}
    assert gates["test-failures"].passed is True
    assert gates["test-failures"].observed == 0
    assert gates["completion"].passed is True
    payload = report.to_dict()
    assert payload["overall"] == "passed"
    execution_payload = next(
        stage for stage in payload["stages"] if stage["name"] == "execution"
    )
    assert execution_payload["data"]["counts"] == {
        "error": 0,
        "failed": 0,
        "passed": 1,
        "skipped": 0,
        "xfail": 1,
        "xpass": 1,
    }
    assert validate_report(payload) == payload


def test_strict_xpass_fails_verification_gate(tmp_path: Path) -> None:
    write(tmp_path, "app.py", "def value():\n    return 1\n")
    write(
        tmp_path,
        "test_strict.py",
        "import pytest\n"
        "@pytest.mark.xfail(strict=True, reason='must fail')\n"
        "def test_strict_xpass(): assert True\n",
    )

    report = run_verification(LocalBackend(), tmp_path, options=_options())

    assert report.overall is OverallStatus.FAILED
    execution = _stage(report, "execution")
    assert execution.status is StageStatus.FAILED
    assert execution.data["counts"] == {
        "passed": 0,
        "failed": 1,
        "skipped": 0,
        "error": 0,
        "xfail": 0,
        "xpass": 0,
    }
    gates = {gate.name: gate for gate in report.gates}
    assert gates["test-failures"].passed is False
    assert gates["test-failures"].observed == 1
    assert gates["completion"].passed is True
    payload = report.to_dict()
    assert payload["overall"] == "failed"
    assert payload["complete"] is False
    serialized_gates = {gate["name"]: gate for gate in payload["gates"]}
    assert serialized_gates["test-failures"]["passed"] is False
    assert serialized_gates["test-failures"]["observed"] == 1
    assert serialized_gates["completion"]["passed"] is True
    execution_stage = next(
        stage for stage in payload["stages"] if stage["name"] == "execution"
    )
    assert execution_stage["status"] == "failed"
    assert execution_stage["data"]["exit_code"] == 1
    assert execution_stage["data"]["counts"] == {
        "error": 0,
        "failed": 1,
        "passed": 0,
        "skipped": 0,
        "xfail": 0,
        "xpass": 0,
    }
    assert json.loads(json.dumps(payload, sort_keys=True)) == payload
