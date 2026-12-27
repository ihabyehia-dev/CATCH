"""Baseline reuse accounting must be conservative and observable."""

from __future__ import annotations

import sys
from pathlib import Path

from catch.mutator.engine import run_mutation
from catch.runtime.backends.local import LocalBackend


def _project(root: Path) -> None:
    for directory in ("src", "tests"):
        (root / directory).mkdir(parents=True)
    for name, value in (("alpha", 1), ("beta", 2)):
        (root / "src" / f"{name}.py").write_text(
            f"def {name}():\n    return {value}\n", encoding="utf-8"
        )
        (root / "tests" / f"test_{name}.py").write_text(
            f"from {name} import {name}\n\ndef test_{name}():\n"
            f"    assert {name}() == {value}\n",
            encoding="utf-8",
        )


def _run(root: Path, *, selected: bool):
    return run_mutation(
        LocalBackend(),
        root,
        files=("src/alpha.py",),
        max_mutants=2,
        trusted_local=True,
        python_executable=sys.executable,
        baseline_args=("-q", "-p", "no:cacheprovider", "-o", "pythonpath=src"),
        select_tests=selected,
    )


def test_reuse_is_reported_without_falsifying_executed_test_counts(
    tmp_path: Path,
) -> None:
    optimized_root = tmp_path / "optimized"
    full_root = tmp_path / "full"
    _project(optimized_root)
    _project(full_root)
    optimized = _run(optimized_root, selected=True)
    full = _run(full_root, selected=False)
    assert optimized.baseline_ok
    assert full.baseline_ok
    assert optimized.counts == full.counts
    assert optimized.score == full.score
    assert optimized.selected_mutants > 0
    assert optimized.reused_baseline_tests == sum(
        result.reused_baseline_tests for result in optimized.results
    )
    assert optimized.reused_baseline_tests > 0
    assert all(
        sum(result.tests.values()) == 1
        for result in optimized.results
        if result.tests is not None
    )
    assert full.reused_baseline_tests == 0
    assert all(result.reused_baseline_tests == 0 for result in full.results)
    assert optimized.to_dict()["selection"]["reused_baseline_tests"] == (
        optimized.reused_baseline_tests
    )


def test_ineligible_project_never_reuses_baseline(tmp_path: Path) -> None:
    _project(tmp_path)
    (tmp_path / "pytest.ini").write_text("[pytest]\npythonpath=src\n", encoding="utf-8")
    report = _run(tmp_path, selected=True)
    assert report.baseline_ok
    assert report.reused_baseline_tests == 0
    assert all(result.reused_baseline_tests == 0 for result in report.results)
