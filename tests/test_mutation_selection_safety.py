"""Security and fallback regression tests for mutation-aware selection."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

import catch.mutator.engine as engine
from catch.runtime.backends.local import LocalBackend
from catch.runtime.enums import ExecutionOutcome
from catch.runtime.models import ExecutionResult
from catch.selection.contract import audit_pure_test_contract
from catch.testing.pytest_adapter import PytestResult


def _project(root: Path) -> None:
    (root / "src").mkdir()
    (root / "tests").mkdir()
    for name, number in (("alpha", 1), ("beta", 2)):
        (root / "src" / f"{name}.py").write_text(
            f"def {name}():\n    return {number}\n", encoding="utf-8"
        )
        (root / "tests" / f"test_{name}.py").write_text(
            f"from {name} import {name}\n\n"
            f"def test_{name}():\n    assert {name}() == {number}\n",
            encoding="utf-8",
        )


def _run(root: Path, *, select: bool = True) -> engine.MutationReport:
    return engine.run_mutation(
        LocalBackend(),
        root,
        files=("src/alpha.py",),
        max_mutants=2,
        trusted_local=True,
        python_executable=sys.executable,
        baseline_args=("-q", "-p", "no:cacheprovider", "-o", "pythonpath=src"),
        select_tests=select,
    )


@pytest.mark.parametrize(
    ("target", "replacement"),
    [
        ("src/alpha.py", "def alpha() -> __import__('os').getcwd():\n    return 1\n"),
        ("src/alpha.py", "def alpha(x, /):\n    return 1\n"),
        ("src/alpha.py", "def alpha() -> int:\n    return 1\n"),
        (
            "tests/test_beta.py",
            "from beta import beta\n\ndef test_beta() -> __import__('os').getcwd():\n    assert beta() == 2\n",
        ),
    ],
)
def test_rejects_executable_or_unsupported_definitions(
    tmp_path: Path, target: str, replacement: str
) -> None:
    _project(tmp_path)
    (tmp_path / target).write_text(replacement, encoding="utf-8")
    audit = audit_pure_test_contract(tmp_path)
    assert not audit.eligible
    assert audit.reasons


def test_rejected_annotation_forces_full_suite(tmp_path: Path) -> None:
    _project(tmp_path)
    (tmp_path / "src" / "alpha.py").write_text(
        "def alpha() -> (1 + 2):\n    return 1\n", encoding="utf-8"
    )
    report = _run(tmp_path)
    assert report.baseline_ok, report.baseline
    assert report.selection_mode == "fallback"
    assert report.selected_mutants == 0
    assert all(
        sum(item.tests.values()) == 2
        for item in report.results
        if item.tests is not None
    )


def test_isolated_baseline_failure_retries_ordinary_full_suite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path)
    actual = engine.run_pytest
    isolated_attempts = 0
    ordinary_attempts = 0

    def simulated_run(*args: object, **kwargs: object) -> PytestResult:
        nonlocal isolated_attempts, ordinary_attempts
        if kwargs.get("isolated_pytest"):
            isolated_attempts += 1
            if isolated_attempts == 1:
                return PytestResult(
                    ExecutionResult(
                        outcome=ExecutionOutcome.FAILED,
                        exit_code=1,
                        backend="local",
                    ),
                    error="injected isolated baseline failure",
                )
        else:
            ordinary_attempts += 1
        return actual(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(engine, "run_pytest", simulated_run)
    report = _run(tmp_path)
    assert report.baseline_ok, report.baseline
    assert isolated_attempts == 1
    assert ordinary_attempts >= 1
    assert report.selection_mode == "fallback"
    assert report.selected_mutants == 0
    assert report.selection_reasons
    assert all(
        sum(item.tests.values()) == 2
        for item in report.results
        if item.tests is not None
    )


def test_optimized_report_discloses_actual_selection(tmp_path: Path) -> None:
    _project(tmp_path)
    report = _run(tmp_path)
    assert report.baseline_ok, report.baseline
    assert report.selection_mode == "optimized"
    assert report.selected_mutants > 0
    assert all(
        sum(item.tests.values()) == 1
        for item in report.results
        if item.tests is not None
    )
    payload = report.to_dict()["selection"]
    assert payload["mode"] == "optimized"
    assert payload["selected_mutants"] == report.selected_mutants


def test_unexpected_selected_collection_reruns_full_suite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path)
    actual = engine.run_pytest
    injected = False
    ordinary_mutant_runs = 0

    def simulated_run(*args: object, **kwargs: object) -> PytestResult:
        nonlocal injected, ordinary_mutant_runs
        root = args[2 - 1]
        selected = tuple(kwargs.get("args", ()))
        if (
            isinstance(root, Path)
            and root != tmp_path
            and any("::test_alpha" in item for item in selected)
            and not injected
        ):
            injected = True
            return PytestResult(
                ExecutionResult(
                    outcome=ExecutionOutcome.FAILED,
                    exit_code=1,
                    backend="local",
                ),
                error="injected missing selected collection",
            )
        if (
            isinstance(root, Path)
            and root != tmp_path
            and not any("::test_alpha" in item for item in selected)
        ):
            ordinary_mutant_runs += 1
        return actual(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(engine, "run_pytest", simulated_run)
    report = _run(tmp_path)
    assert injected
    assert ordinary_mutant_runs > 0
    assert report.baseline_ok
    assert report.fallback_mutants >= 1
    assert report.workspace_cleaned
    assert report.original_preserved
