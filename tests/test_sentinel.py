"""Phase 6 Sentinel tests: structured diagnostics and safe report handling."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from catch.runtime.backends.local import LocalBackend
from catch.runtime.enums import ExecutionOutcome
from catch.runtime.models import ExecutionResult
from catch.sentinel import (
    SENTINEL_SCHEMA_VERSION,
    DiagnosticReport,
    FailureCategory,
    build_diagnostic_report,
    compare_reports,
    ingest_pytest_result,
    load_report,
    render_text,
    write_report,
)
from catch.testing.pytest_adapter import (
    PytestResult,
    run_pytest,
)
from catch.testing.pytest_adapter import TestCase as PytestCase
from conftest import write

_ASSERTION_MESSAGE = (
    "    def test_add():\n"
    ">       assert 1 + 2 == 4\n"
    "E       assert 3 == 4\n"
    "E        +  where 3 = 1 + 2\n"
    "\n"
    "test_calc.py:4: AssertionError\n"
)


def _report(
    tests: tuple[tuple[str, str, str], ...],
    *,
    outcome: ExecutionOutcome = ExecutionOutcome.FAILED,
    exit_code: int | None = 1,
    report_complete: bool = True,
    error: str = "",
    stderr: str = "",
    output_truncated: bool = False,
) -> DiagnosticReport:
    execution = ExecutionResult(
        outcome=outcome,
        exit_code=exit_code,
        backend="local",
        stderr=stderr,
        output_truncated=output_truncated,
    )
    return build_diagnostic_report(
        execution,
        tests,
        report_complete=report_complete,
        error=error,
    )


def test_sentinel_categorizes_assertion_runtime_import_and_collection_errors() -> None:
    runtime_message = (
        "test_calc.py:8: in test_div\n"
        "    return a / b\n"
        "E   ZeroDivisionError: division by zero\n"
    )
    import_message = (
        "test_import.py:1: in <module>\n"
        "    import missing_dep\n"
        "E   ModuleNotFoundError: No module named 'missing_dep'\n"
    )
    collection_message = (
        "test_broken.py:1: in <module>\n"
        "    def broken(:\n"
        "E   SyntaxError: invalid syntax\n"
    )
    report = _report(
        (
            ("test_calc.py::test_add", "failed", _ASSERTION_MESSAGE),
            ("test_calc.py::test_div", "failed", runtime_message),
            ("collection:test_import.py", "error", import_message),
            ("collection:test_broken.py", "error", collection_message),
        )
    )
    by_id = {item.test_id: item for item in report.items}
    assertion = by_id["test_calc.py::test_add"]
    assert assertion.category is FailureCategory.ASSERTION_FAILURE
    assert assertion.exception_type == "AssertionError"
    assert assertion.location == "test_calc.py:4"
    assert any("observed" in line or "reported" in line for line in assertion.observed)
    assert assertion.inferred
    assert all(isinstance(line, str) for line in assertion.inferred)
    assert "assert 3 == 4" in assertion.message

    runtime = by_id["test_calc.py::test_div"]
    assert runtime.category is FailureCategory.RUNTIME_EXCEPTION
    assert runtime.exception_type == "ZeroDivisionError"
    assert runtime.location == "test_calc.py:8"
    assert [frame.function for frame in runtime.frames] == ["test_div"]
    assert any("ZeroDivisionError" in line for line in runtime.observed)

    imported = by_id["collection:test_import.py"]
    assert imported.category is FailureCategory.IMPORT_ERROR
    assert imported.exception_type == "ModuleNotFoundError"
    assert imported.location == "test_import.py:1"

    broken = by_id["collection:test_broken.py"]
    assert broken.category is FailureCategory.COLLECTION_ERROR
    assert broken.exception_type == "SyntaxError"
    assert report.has_failures
    assert not report.has_infrastructure_error
    assert report.summary["failed"] == 2
    assert report.summary["error"] == 2
    assert report.summary["diagnostics"] == 4


def test_sentinel_keeps_observed_facts_distinct_from_inferences() -> None:
    report = _report(
        (("tests/test_m.py::test_a", "failed", "AssertionError: values differ"),)
    )
    item = report.items[0]
    assert item.observed
    assert item.inferred
    assert set(item.observed).isdisjoint(item.inferred)
    assert all(item.observed)
    assert item.to_dict()["category"] == "assertion-failure"
    assert json.loads(json.dumps(report.to_dict()))["schema_version"] == 1


def test_sentinel_groups_equivalent_failures_and_compares_reports() -> None:
    previous = _report(
        (
            ("tests/test_m.py::test_a", "failed", "AssertionError: values differ"),
            ("tests/test_m.py::test_b", "failed", "AssertionError: values differ"),
            ("tests/test_old.py::test_old", "failed", "ValueError: old failure"),
        )
    )
    assert len(previous.groups) == 2
    differing = [group for group in previous.groups if group.count == 2]
    assert len(differing) == 1
    assert differing[0].tests == (
        "tests/test_m.py::test_a",
        "tests/test_m.py::test_b",
    )
    current = _report(
        (
            ("tests/test_m.py::test_a", "failed", "AssertionError: values differ"),
            ("tests/test_m.py::test_b", "failed", "AssertionError: values differ"),
            ("tests/test_new.py::test_new", "failed", "KeyError: missing"),
        )
    )
    comparison = compare_reports(previous, current)
    assert comparison["new"]
    assert comparison["resolved"]
    assert comparison["persisting"]
    assert comparison["previous_total"] == 2
    assert comparison["current_total"] == 2
    assert isinstance(comparison["improved"], bool)

    identical = compare_reports(current, current)
    assert identical["new"] == []
    assert identical["resolved"] == []
    assert len(identical["persisting"]) == 2
    assert identical["improved"] is False


def test_sentinel_handles_timeout_infrastructure_crash_and_incomplete_reports() -> None:
    timeout = _report(
        (),
        outcome=ExecutionOutcome.TIMEOUT,
        exit_code=124,
        report_complete=False,
        error="timed out",
    )
    assert any(item.category is FailureCategory.TIMEOUT for item in timeout.items)
    assert timeout.items[0].test_id == "<execution>"
    assert not timeout.has_infrastructure_error

    infrastructure = _report(
        (),
        outcome=ExecutionOutcome.INFRASTRUCTURE_FAILURE,
        exit_code=None,
        report_complete=False,
        stderr="backend unavailable",
    )
    assert infrastructure.has_infrastructure_error
    assert infrastructure.items[0].category is FailureCategory.INFRASTRUCTURE_ERROR

    missing_dependency = _report(
        (),
        outcome=ExecutionOutcome.FAILED,
        exit_code=1,
        report_complete=False,
        error="pytest is not installed in the execution environment",
    )
    assert missing_dependency.items[0].category is FailureCategory.INFRASTRUCTURE_ERROR
    assert missing_dependency.items[0].exception_type == "MissingTestDependency"

    crash = _report(
        (),
        outcome=ExecutionOutcome.FAILED,
        exit_code=139,
        report_complete=False,
        error="",
    )
    assert crash.items[0].category is FailureCategory.PROCESS_CRASH

    incomplete = _report(
        (),
        outcome=ExecutionOutcome.FAILED,
        exit_code=1,
        report_complete=False,
        error="truncated report envelope",
    )
    assert incomplete.items[0].category is FailureCategory.INCOMPLETE_REPORT

    unexplained = _report(
        (), outcome=ExecutionOutcome.FAILED, exit_code=1, report_complete=True
    )
    assert unexplained.items[0].exception_type == "UnexplainedFailure"

    truncated = _report(
        (),
        outcome=ExecutionOutcome.SUCCESS,
        exit_code=0,
        report_complete=True,
        output_truncated=True,
    )
    assert truncated.items == ()
    assert any("truncated" in line for line in truncated.observations)
    assert truncated.inferences


def test_sentinel_cleans_control_characters_and_bounds_malformed_messages() -> None:
    huge = "\x00\x1b[31m" + "x" * 100_000
    report = _report(
        (
            ("tests/test_m.py::test_weird", "failed", huge),
            ("tests/test_m.py::test_empty", "error", ""),
        ),
        outcome=ExecutionOutcome.SUCCESS,
        exit_code=0,
    )
    item = next(entry for entry in report.items if entry.test_id.endswith("test_weird"))
    assert "\x00" not in item.message
    assert "\x1b" not in item.message
    assert len(item.message) < 1300
    assert item.message.endswith("...[truncated]")
    empty = next(
        entry for entry in report.items if entry.test_id.endswith("test_empty")
    )
    assert empty.category is FailureCategory.RUNTIME_EXCEPTION
    assert empty.exception_type == "TestError"
    assert isinstance(empty.location, str)
    assert report.execution_outcome == "success"
    rendered = render_text(report)
    assert "test_weird" in rendered
    assert "\x00" not in rendered
    assert "\x1b" not in rendered


def test_sentinel_save_load_roundtrip_and_text_rendering(tmp_path: Path) -> None:
    report = _report(
        (("tests/test_calc.py::test_add", "failed", _ASSERTION_MESSAGE),),
    )
    path = tmp_path / "sentinel.json"
    payload = report.to_dict()
    write_report(path, payload)
    loaded = load_report(path)
    assert loaded.execution_outcome == "failed"
    assert loaded.exit_code == 1
    assert loaded.report_complete is True
    assert loaded.summary["failed"] == 1
    assert len(loaded.groups) == len(report.groups)
    assert loaded.groups[0].category is FailureCategory.ASSERTION_FAILURE
    assert loaded.groups[0].tests == ("tests/test_calc.py::test_add",)
    assert loaded.observations
    assert loaded.groups[0].observed
    assert loaded.groups[0].inferred
    text = render_text(loaded)
    assert "CATCH Sentinel diagnostics" in text
    assert "assertion-failure" in text
    assert "tests/test_calc.py::test_add" in text
    assert SENTINEL_SCHEMA_VERSION == 1

    # Overwriting an existing regular file is atomic and permitted.
    write_report(path, payload)
    assert load_report(path).summary == loaded.summary


@pytest.mark.parametrize(
    "mutate",
    [
        lambda data: [],
        lambda data: {**data, "schema_version": 2},
        lambda data: {**data, "schema_version": True},
        lambda data: {**data, "groups": "no"},
        lambda data: {**data, "groups": [1]},
        lambda data: {**data, "groups": [{"category": "unknown"}]},
        lambda data: {**data, "groups": [{"category": "timeout", "tests": [1]}]},
        lambda data: {**data, "groups": [{"category": "timeout", "count": "1"}]},
        lambda data: {**data, "groups": [{"category": "timeout", "count": True}]},
        lambda data: {**data, "groups": [{"category": "timeout", "location": 5}]},
        lambda data: {**data, "groups": [{"category": "timeout", "observed": "oops"}]},
        lambda data: {**data, "execution": []},
        lambda data: {**data, "execution": {"outcome": 5}},
        lambda data: {**data, "execution": {"exit_code": "1"}},
        lambda data: {**data, "report_complete": "yes"},
        lambda data: {**data, "error": 123},
        lambda data: {**data, "summary": []},
        lambda data: {**data, "summary": {"failed": "1"}},
        lambda data: {**data, "observations": "oops"},
        lambda data: {**data, "inferences": [1]},
    ],
)
def test_sentinel_load_report_rejects_malformed_payloads(
    tmp_path: Path, mutate: Any
) -> None:
    base = _report(
        (("tests/test_m.py::test_a", "failed", "AssertionError: nope"),)
    ).to_dict()
    data = mutate(base)
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        load_report(path)


def test_sentinel_load_report_rejects_invalid_files_and_symlinks(
    tmp_path: Path,
) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError):
        load_report(bad)
    with pytest.raises(ValueError):
        load_report(tmp_path / "missing.json")
    with pytest.raises(ValueError):
        write_report(tmp_path / "missing-dir" / "report.json", {"ok": True})
    target = tmp_path / "target.json"
    target.write_text("{}", encoding="utf-8")
    link = tmp_path / "link.json"
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation is not permitted in this environment")
    with pytest.raises(ValueError):
        load_report(link)
    with pytest.raises(ValueError):
        write_report(link, {"ok": True})


def test_sentinel_integrates_with_real_pytest_results(tmp_path: Path) -> None:
    write(
        tmp_path,
        "test_sample.py",
        "import pytest\n"
        "def test_pass():\n    assert 1 == 1\n"
        "def test_assertion():\n    assert 1 + 2 == 4\n"
        "def test_runtime():\n    raise ZeroDivisionError('division by zero')\n"
        "def test_skipped():\n    pytest.skip('later')\n",
    )
    result = run_pytest(
        LocalBackend(),
        tmp_path,
        args=("-q", "-p", "no:cacheprovider"),
        trusted_local=True,
        python_executable=sys.executable,
    )
    assert result.report_complete
    report = ingest_pytest_result(result)
    assert report.report_complete
    assert report.summary["passed"] == 1
    assert report.summary["failed"] == 2
    assert report.summary["skipped"] == 1
    categories = {item.category for item in report.items}
    assert FailureCategory.ASSERTION_FAILURE in categories
    assert FailureCategory.RUNTIME_EXCEPTION in categories
    assert any(item.test_id.endswith("test_assertion") for item in report.items)
    runtime_items = [
        item for item in report.items if item.test_id.endswith("test_runtime")
    ]
    assert runtime_items
    assert runtime_items[0].exception_type == "ZeroDivisionError"
    assert runtime_items[0].location is not None
    assert runtime_items[0].location.startswith("test_sample.py:")


def test_sentinel_ingests_coverage_records_with_typed_testcases() -> None:
    execution = ExecutionResult(
        outcome=ExecutionOutcome.FAILED, exit_code=1, backend="local"
    )
    result = PytestResult(
        execution=execution,
        tests=(
            PytestCase("test_a.py::test_one", "failed", 0.01, "AssertionError: one"),
            PytestCase("collection:test_b.py", "error", 0.0, "SyntaxError: invalid"),
        ),
        report_complete=True,
    )
    report = ingest_pytest_result(result)
    assert report.summary == {
        "diagnostics": 2,
        "error": 1,
        "failed": 1,
        "groups": 2,
    }
    assert {item.category for item in report.items} == {
        FailureCategory.ASSERTION_FAILURE,
        FailureCategory.COLLECTION_ERROR,
    }
