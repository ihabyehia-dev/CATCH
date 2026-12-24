"""Reproducible end-to-end real pytest comparison for audited synthetic suites.

Usage: PYTHONPATH=src python tools/benchmark_phase4_matrix.py
No claims about real application suites; this micro-domain excludes fixtures/plugins.
"""

from __future__ import annotations

import json
import os
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

from catch.runtime.backends.local import LocalBackend
from catch.selection.pytest_pure import run_pure_pytest


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, timeout=20
    )


def _project(root: Path, count: int) -> None:
    (root / "src").mkdir()
    (root / "tests").mkdir()
    for i in range(count):
        (root / "src" / f"module{i}.py").write_text(
            f"def value():\n    return {i}\n", encoding="utf-8", newline="\n"
        )
        (root / "tests" / f"test_module{i}.py").write_text(
            f"from module{i} import value\n\ndef test_value():\n    assert value() == {i}\n",
            encoding="utf-8",
            newline="\n",
        )
    _git(root, "init", "-q")
    _git(root, "config", "core.autocrlf", "false")
    _git(root, "add", ".")
    _git(
        root,
        "-c",
        "user.name=Benchmark",
        "-c",
        "user.email=bench@example.org",
        "commit",
        "-qm",
        "baseline",
    )
    (root / "src" / "module0.py").write_text(
        "def value():\n    return 0\n\n", encoding="utf-8", newline="\n"
    )


def main() -> None:
    output = []
    with tempfile.TemporaryDirectory(prefix="catch-phase4-matrix-") as temp:
        sizes = tuple(
            int(n) for n in os.environ.get("CATCH_BENCH_SIZES", "12,48,120").split(",")
        )
        trials = int(os.environ.get("CATCH_BENCH_TRIALS", "5"))
        for count in sizes:
            root = Path(temp) / f"suite-{count}"
            root.mkdir()
            _project(root, count)
            runs: dict[str, list[float]] = {"full": [], "optimized": []}
            selected = excluded = None
            # Alternating order avoids systematically favoring either mode.
            for trial in range(trials):
                modes = (False, True) if trial % 2 else (True, False)
                for optimized in modes:
                    started = time.perf_counter()
                    result = run_pure_pytest(
                        root, optimized=optimized, backend=LocalBackend()
                    )
                    elapsed = time.perf_counter() - started
                    if result.returncode != 0:
                        raise RuntimeError(
                            f"{count} {optimized}: {result.status} {result.reasons} {result.stderr}"
                        )
                    label = "optimized" if optimized else "full"
                    runs[label].append(round(elapsed, 6))
                    if optimized:
                        selected, excluded = len(result.selected), len(result.excluded)
            full = statistics.median(runs["full"])
            opt = statistics.median(runs["optimized"])
            output.append(
                {
                    "tests": count,
                    "selected": selected,
                    "excluded": excluded,
                    "full_seconds": runs["full"],
                    "optimized_seconds": runs["optimized"],
                    "median_full_seconds": round(full, 6),
                    "median_optimized_seconds": round(opt, 6),
                    "speedup_full_over_optimized": round(full / opt, 3),
                    "full_range_seconds": round(
                        max(runs["full"]) - min(runs["full"]), 6
                    ),
                    "optimized_range_seconds": round(
                        max(runs["optimized"]) - min(runs["optimized"]), 6
                    ),
                }
            )
    print(
        json.dumps(
            {
                "environment": "synthetic literal-only suites; real pytest through Phase 3 LocalBackend",
                "trials_per_mode": trials,
                "includes": "audit, change detection, pytest startup and test execution",
                "cache": "warm, alternating order; no cold-cache claim",
                "results": output,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
