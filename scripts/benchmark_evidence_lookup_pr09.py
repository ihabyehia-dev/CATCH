"""Deterministic benchmark: baseline vs optimized selection evidence lookup.

Reproduces the Phase C1 change in ``catch.selection.evidence.build_evidence``.
The baseline implementation is reproduced verbatim from the repository HEAD
prior to the optimization (list membership and linear duration lookup); the
optimized implementation is the current ``build_evidence``.

Run with the project interpreter:
    python scripts/benchmark_evidence_lookup_pr09.py
"""

from __future__ import annotations

import json
import os
import platform
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from catch.runtime.enums import ExecutionOutcome
from catch.runtime.models import ExecutionResult
from catch.scope.coverage import CoverageResult
from catch.selection.evidence import VERSION, build_evidence, fingerprint

_SOURCE_FILES = 100
_TEST_FILES = 60
_DATASET_SIZES = (1000, 3000, 6000)
_ITERATIONS = {1000: 9, 3000: 9, 6000: 7}
_WARMUPS = 2


def _baseline_build_evidence(root: Path, result: CoverageResult) -> dict[str, Any]:
    """Pre-optimization implementation from HEAD (quadratic lookups)."""
    if not result.report_complete or result.execution.exit_code != 0:
        raise ValueError("Only complete passing full-suite runs can build evidence")
    tests = result.tests
    if not tests or any(t["outcome"] != "passed" for t in tests):
        raise ValueError("All collected tests must pass to build evidence")
    names = [t["nodeid"] for t in tests]
    if len(set(names)) != len(names) or any(
        name.startswith("collection:") for name in names
    ):
        raise ValueError("Invalid test collection")
    observed = dict(result.test_files)
    if any(name not in names for name in observed):
        raise ValueError("Coverage references unknown test")
    return {
        "schema_version": VERSION,
        "fingerprint": fingerprint(root),
        "stable_fingerprint": fingerprint(root, stable_only=True),
        "source_manifest": sorted(
            p.relative_to(root).as_posix()
            for p in root.rglob("*.py")
            if p.is_file()
            and not any(
                part
                in (
                    ".git",
                    ".venv",
                    "venv",
                    "__pycache__",
                    ".pytest_cache",
                    ".mypy_cache",
                    ".ruff_cache",
                    ".tox",
                )
                for part in p.relative_to(root).parts
            )
        ),
        "tests": {
            name: {
                "files": list(observed.get(name, ())),
                "duration_seconds": next(
                    t["duration_seconds"] for t in tests if t["nodeid"] == name
                ),
            }
            for name in sorted(names)
        },
        "complete": True,
    }


def _make_workspace(root: Path) -> None:
    (root / "src").mkdir()
    (root / "tests").mkdir()
    for index in range(_SOURCE_FILES):
        (root / "src" / f"mod_{index:03}.py").write_text(
            f"def f_{index}():\n    return {index}\n", encoding="utf-8"
        )
    for index in range(_TEST_FILES):
        (root / "tests" / f"test_group_{index:02}.py").write_text(
            "def test_ok():\n    assert True\n", encoding="utf-8"
        )


def _make_result(count: int) -> CoverageResult:
    tests = tuple(
        {
            "nodeid": f"tests/test_group_{index % _TEST_FILES:02}.py::test_{index:05}",
            "outcome": "passed",
            "duration_seconds": index / 10000.0,
            "message": "",
        }
        for index in range(count)
    )
    observed = tuple(
        (
            f"tests/test_group_{index % _TEST_FILES:02}.py::test_{index:05}",
            (f"src/mod_{index % _SOURCE_FILES:03}.py",),
        )
        for index in range(0, count, 2)
    )
    return CoverageResult(
        execution=ExecutionResult(
            outcome=ExecutionOutcome.SUCCESS, exit_code=0, backend="local"
        ),
        tests=tests,
        report_complete=True,
        test_files=observed,
    )


def _measure(root: Path, result: CoverageResult, iterations: int) -> dict[str, Any]:
    current = build_evidence(root, result)
    baseline = _baseline_build_evidence(root, result)
    equivalent = current == baseline
    if not equivalent:
        raise RuntimeError("Baseline and optimized evidence outputs differ")

    for _ in range(_WARMUPS):
        build_evidence(root, result)
        _baseline_build_evidence(root, result)

    timings: dict[str, list[float]] = {"baseline": [], "optimized": []}
    implementations = (
        ("baseline", _baseline_build_evidence),
        ("optimized", build_evidence),
    )
    for iteration in range(iterations):
        order = implementations if iteration % 2 == 0 else implementations[::-1]
        for label, function in order:
            start = time.perf_counter()
            function(root, result)
            timings[label].append(time.perf_counter() - start)

    def summary(values: list[float]) -> dict[str, Any]:
        return {
            "samples_seconds": [round(value, 6) for value in values],
            "median_seconds": round(statistics.median(values), 6),
            "mean_seconds": round(statistics.mean(values), 6),
            "stdev_seconds": round(statistics.stdev(values), 6),
            "min_seconds": round(min(values), 6),
            "max_seconds": round(max(values), 6),
        }

    baseline_summary = summary(timings["baseline"])
    optimized_summary = summary(timings["optimized"])
    return {
        "equivalent_output": equivalent,
        "baseline": baseline_summary,
        "optimized": optimized_summary,
        "median_speedup": round(
            baseline_summary["median_seconds"] / optimized_summary["median_seconds"],
            3,
        ),
    }


def main() -> None:
    report: dict[str, Any] = {
        "environment": {
            "platform": platform.platform(),
            "python_version": platform.python_version(),
            "python_executable": sys.executable,
            "cpu_count": os.cpu_count(),
        },
        "dataset": {
            "source_files": _SOURCE_FILES,
            "test_files": _TEST_FILES,
            "tests_per_size": list(_DATASET_SIZES),
            "covered_test_fraction": 0.5,
            "workspace": "generated deterministic temporary directory",
        },
        "method": {
            "iterations": {str(size): _ITERATIONS[size] for size in _DATASET_SIZES},
            "warmups": _WARMUPS,
            "ordering": "warm filesystem cache, alternating baseline/optimized order",
            "timer": "time.perf_counter wall clock around build_evidence call",
            "baseline": "HEAD list membership and linear next() duration lookup",
            "optimized": "set membership and dict duration lookup",
            "correctness_check": "full output equality asserted for every size",
        },
        "results": [],
    }
    with tempfile.TemporaryDirectory(prefix="catch-evidence-bench-") as folder:
        root = Path(folder)
        _make_workspace(root)
        for size in _DATASET_SIZES:
            result = _make_result(size)
            measured = _measure(root, result, _ITERATIONS[size])
            report["results"].append({"tests": size, **measured})
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
