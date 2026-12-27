"""Repeatable PR 4 micro-benchmark; reports medians without promising speedups.

Run with the same Python interpreter used to install CATCH:
    python scripts/benchmark_mutation_selection_pr04.py
"""

from __future__ import annotations

import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

from catch.mutator.engine import run_mutation
from catch.runtime.backends.local import LocalBackend

REPEATS = 3
TEST_PAIRS = 12


def make_project(root: Path) -> None:
    (root / "src").mkdir()
    (root / "tests").mkdir()
    for index in range(TEST_PAIRS):
        name = f"module_{index:02}"
        (root / "src" / f"{name}.py").write_text(
            f"def value_{index:02}():\n    return {index + 1}\n",
            encoding="utf-8",
        )
        (root / "tests" / f"test_{name}.py").write_text(
            f"from {name} import value_{index:02}\n\n"
            f"def test_value_{index:02}():\n"
            f"    assert value_{index:02}() == {index + 1}\n",
            encoding="utf-8",
        )


def run_case(*, select: bool) -> tuple[float, object]:
    with tempfile.TemporaryDirectory(prefix="catch-pr04-benchmark-") as folder:
        root = Path(folder)
        make_project(root)
        start = time.perf_counter()
        report = run_mutation(
            LocalBackend(),
            root,
            files=("src/module_00.py",),
            max_mutants=2,
            trusted_local=True,
            python_executable=sys.executable,
            baseline_args=("-q", "-p", "no:cacheprovider", "-o", "pythonpath=src"),
            select_tests=select,
        )
        elapsed = time.perf_counter() - start
        if (
            not report.baseline_ok
            or not report.original_preserved
            or not report.workspace_cleaned
        ):
            raise RuntimeError(
                f"Invalid benchmark run: {report.error or report.baseline}"
            )
        return elapsed, report


def main() -> None:
    full_times = []
    optimized_times = []
    counts = []
    for repeat in range(REPEATS):
        # Alternate ordering to reduce bias from cold imports and caches.
        order = (True, False) if repeat % 2 else (False, True)
        results = {mode: run_case(select=mode) for mode in order}
        full_seconds, full = results[False]
        selected_seconds, selected = results[True]
        if full.counts != selected.counts or full.score != selected.score:
            raise RuntimeError("Mutation score or status changed between modes")
        full_times.append(full_seconds)
        optimized_times.append(selected_seconds)
        counts.append(
            {
                "full": sum(
                    sum(item.tests.values()) for item in full.results if item.tests
                ),
                "selected": sum(
                    sum(item.tests.values()) for item in selected.results if item.tests
                ),
                "selection_mode": selected.selection_mode,
            }
        )
    full_median = statistics.median(full_times)
    optimized_median = statistics.median(optimized_times)
    print(
        json.dumps(
            {
                "repeats": REPEATS,
                "test_pairs": TEST_PAIRS,
                "full_seconds": full_times,
                "optimized_seconds": optimized_times,
                "full_median_seconds": round(full_median, 4),
                "optimized_median_seconds": round(optimized_median, 4),
                "median_speedup_percent": round(
                    100 * (1 - optimized_median / full_median), 2
                ),
                "executed_tests": counts,
                "note": "Restricted literal-only microdomain; not representative of arbitrary pytest projects",
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
