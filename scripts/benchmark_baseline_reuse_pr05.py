"""Compare PR 5 baseline reuse against the same engine with reuse disabled.

Run: python scripts/benchmark_baseline_reuse_pr05.py
The control retains PR 4's mutation-aware test selection.
"""

from __future__ import annotations

import json
import statistics
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from catch.mutator.engine import run_mutation
from catch.runtime.backends.local import LocalBackend

REPEATS = 3


def make_project(root: Path) -> None:
    (root / "src").mkdir()
    (root / "tests").mkdir()
    (root / "src" / "alpha.py").write_text(
        "def observed():\n    return 1\n\ndef unobserved():\n    return 2\n",
        encoding="utf-8",
    )
    (root / "tests" / "test_alpha.py").write_text(
        "from alpha import observed\n\ndef test_observed():\n"
        "    assert observed() == 1\n",
        encoding="utf-8",
    )


def run_case(*, reuse: bool) -> tuple[float, object]:
    with tempfile.TemporaryDirectory(prefix="catch-pr05-bench-") as directory:
        root = Path(directory)
        make_project(root)
        start = time.perf_counter()
        if reuse:
            report = _execute(root)
        else:
            with patch(
                "catch.mutator.engine._baseline_reusable_for_unobserved_function",
                return_value=False,
            ):
                report = _execute(root)
        elapsed = time.perf_counter() - start
        if not (
            report.baseline_ok
            and report.original_preserved
            and report.workspace_cleaned
        ):
            raise RuntimeError(
                f"Invalid benchmark run: {report.error or report.baseline}"
            )
        return elapsed, report


def _execute(root: Path):
    return run_mutation(
        LocalBackend(),
        root,
        files=("src/alpha.py",),
        max_mutants=20,
        trusted_local=True,
        python_executable=sys.executable,
        baseline_args=("-q", "-p", "no:cacheprovider", "-o", "pythonpath=src"),
        select_tests=True,
    )


def main() -> None:
    control_times: list[float] = []
    reuse_times: list[float] = []
    reused_counts: list[int] = []
    for repeat in range(REPEATS):
        order = (True, False) if repeat % 2 else (False, True)
        results = {mode: run_case(reuse=mode) for mode in order}
        control_seconds, control = results[False]
        reuse_seconds, optimized = results[True]
        control_statuses = [(item.id, item.status.value) for item in control.results]
        reuse_statuses = [(item.id, item.status.value) for item in optimized.results]
        if (
            control_statuses != reuse_statuses
            or control.counts != optimized.counts
            or control.score != optimized.score
        ):
            raise RuntimeError("Mutation classification, counts, or score changed")
        if optimized.reused_baseline_tests <= control.reused_baseline_tests:
            raise RuntimeError("Benchmark did not exercise PR 5 baseline reuse")
        control_times.append(control_seconds)
        reuse_times.append(reuse_seconds)
        reused_counts.append(optimized.reused_baseline_tests)
    before = statistics.median(control_times)
    after = statistics.median(reuse_times)
    print(
        json.dumps(
            {
                "repeats": REPEATS,
                "control": "PR 4 behavior: test selection enabled, PR 5 reuse disabled",
                "control_seconds": control_times,
                "pr05_seconds": reuse_times,
                "control_median_seconds": round(before, 4),
                "pr05_median_seconds": round(after, 4),
                "median_speedup_percent": round(100 * (1 - after / before), 2),
                "baseline_results_reused_per_run": reused_counts,
                "mutation_classification_unchanged": True,
                "note": "Restricted literal-return fixture; not a general-project speedup claim.",
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
