"""Regression tests for consistent pytest arguments in mutation baselines."""

from __future__ import annotations

import sys
from pathlib import Path

from catch.mutator.engine import run_mutation
from catch.runtime.backends.local import LocalBackend


def _project(root: Path, *, selected_passes: bool) -> None:
    (root / "calc.py").write_text(
        "def add(a, b):\n    return a + b\n", encoding="utf-8"
    )
    expected = 5 if selected_passes else 6
    (root / "test_calc.py").write_text(
        "from calc import add\n\n"
        f"def test_add():\n    assert add(2, 3) == {expected}\n",
        encoding="utf-8",
    )
    (root / "test_unrelated.py").write_text(
        "def test_unrelated():\n    assert True\n", encoding="utf-8"
    )


def _mutate(root: Path):
    return run_mutation(
        LocalBackend(),
        root,
        files=("calc.py",),
        max_mutants=1,
        max_per_file=1,
        timeout_seconds=20.0,
        trusted_local=True,
        python_executable=sys.executable,
        baseline_args=("-q", "-p", "no:cacheprovider"),
        extra_args=("test_calc.py",),
    )


def test_baseline_and_mutants_use_requested_test_file(tmp_path: Path) -> None:
    _project(tmp_path, selected_passes=True)
    original = (tmp_path / "calc.py").read_bytes()
    report = _mutate(tmp_path)

    assert report.baseline_ok, report.baseline
    assert report.baseline["counts"]["passed"] == 1
    assert len(report.results) == 1
    assert report.results[0].tests is not None
    assert sum(report.results[0].tests.values()) == 1
    assert report.original_preserved
    assert report.workspace_cleaned
    assert (tmp_path / "calc.py").read_bytes() == original


def test_selected_baseline_failure_prevents_mutation(tmp_path: Path) -> None:
    _project(tmp_path, selected_passes=False)
    report = _mutate(tmp_path)

    assert not report.baseline_ok
    assert report.baseline["counts"]["failed"] == 1
    assert report.results == ()
    assert report.score is None
    assert report.original_preserved
    assert report.workspace_cleaned
