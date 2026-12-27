
"""End-to-end regression tests for optional mutation-aware test selection."""

from __future__ import annotations

import sys
from pathlib import Path

from catch.mutator.engine import run_mutation
from catch.runtime.backends.local import LocalBackend


def _project(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "src").mkdir()
    (root / "tests").mkdir()

    (root / "src" / "alpha.py").write_text(
        "def alpha():\n    return 1\n",
        encoding="utf-8",
    )
    (root / "src" / "beta.py").write_text(
        "def beta():\n    return 2\n",
        encoding="utf-8",
    )
    (root / "tests" / "test_alpha.py").write_text(
        "from alpha import alpha\n\n"
        "def test_alpha():\n"
        "    assert alpha() == 1\n",
        encoding="utf-8",
    )
    (root / "tests" / "test_beta.py").write_text(
        "from beta import beta\n\n"
        "def test_beta():\n"
        "    assert beta() == 2\n",
        encoding="utf-8",
    )


def _run(root: Path, *, select: bool):
    return run_mutation(
        LocalBackend(),
        root,
        files=("src/alpha.py",),
        max_mutants=3,
        trusted_local=True,
        python_executable=sys.executable,
        baseline_args=(
            "-q",
            "-p",
            "no:cacheprovider",
            "-o",
            "pythonpath=src",
        ),
        select_tests=select,
    )


def test_selection_matches_full_suite_and_reduces_per_mutant_tests(
    tmp_path: Path,
) -> None:
    full_root = tmp_path / "full"
    selected_root = tmp_path / "selected"
    _project(full_root)
    _project(selected_root)

    original = (selected_root / "src" / "alpha.py").read_bytes()

    full = _run(full_root, select=False)
    selected = _run(selected_root, select=True)

    assert full.baseline_ok, full.baseline
    assert selected.baseline_ok, selected.baseline
    assert full.score == selected.score
    assert full.counts == selected.counts

    assert [item.status for item in full.results] == [
        item.status for item in selected.results
    ]

    full_test_counts = [
        sum(item.tests.values())
        for item in full.results
        if item.tests is not None
    ]
    selected_test_counts = [
        sum(item.tests.values())
        for item in selected.results
        if item.tests is not None
    ]

    assert full_test_counts
    assert len(full_test_counts) == len(selected_test_counts)
    assert all(count == 2 for count in full_test_counts)
    assert all(count == 1 for count in selected_test_counts)

    assert selected.original_preserved
    assert selected.workspace_cleaned
    assert (selected_root / "src" / "alpha.py").read_bytes() == original


def test_unsupported_pytest_configuration_uses_full_suite(
    tmp_path: Path,
) -> None:
    _project(tmp_path)

    (tmp_path / "pytest.ini").write_text(
        "[pytest]\npythonpath = src\n",
        encoding="utf-8",
    )

    report = _run(tmp_path, select=True)

    assert report.baseline_ok, report.baseline
    assert all(
        sum(item.tests.values()) == 2
        for item in report.results
        if item.tests is not None
    )


def test_cache_files_trigger_safe_full_suite_fallback(
    tmp_path: Path,
) -> None:
    _project(tmp_path)

    full = _run(tmp_path, select=False)
    assert full.baseline_ok

    # A previous normal run can create Python bytecode caches.
    # These must not be silently treated as safe for optimization.
    cache_dirs = list(tmp_path.rglob("__pycache__"))
    assert cache_dirs

    selected = _run(tmp_path, select=True)

    assert selected.baseline_ok, selected.baseline
    assert selected.score == full.score
    assert selected.counts == full.counts
    assert all(
        sum(item.tests.values()) == 2
        for item in selected.results
        if item.tests is not None
    )
    assert selected.original_preserved
    assert selected.workspace_cleaned
