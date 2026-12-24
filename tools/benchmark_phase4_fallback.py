"""Measure real end-to-end conservative fallback overhead against pytest.

This benchmark intentionally does not claim safe test exclusions or speedups.
"""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def run(command: list[str], root: Path) -> float:
    start = time.perf_counter()
    result = subprocess.run(
        command, cwd=root, capture_output=True, text=True, timeout=90, check=False
    )
    duration = time.perf_counter() - start
    if result.returncode:
        raise RuntimeError(
            f"Command failed: {command}\n{result.stdout}\n{result.stderr}"
        )
    return duration


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repetitions", type=int, default=5)
    parser.add_argument("--tests", type=int, default=12)
    parser.add_argument(
        "--output", type=Path, default=Path("phase4-fallback-benchmark.json")
    )
    args = parser.parse_args()
    if args.repetitions < 5 or args.tests < 2:
        parser.error("Use at least five repetitions and two tests")
    with tempfile.TemporaryDirectory(prefix="catch-phase4-benchmark-") as folder:
        root = Path(folder)
        (root / "tests").mkdir()
        (root / "src").mkdir()
        for i in range(args.tests):
            (root / "src" / f"group_{i}.py").write_text(
                f"VALUE = {i}\n", encoding="utf-8"
            )
            (root / "tests" / f"test_group_{i}.py").write_text(
                f"def test_group_{i}():\n    assert {i} == {i}\n", encoding="utf-8"
            )
        subprocess.run(["git", "init", "-q"], cwd=root, check=True, capture_output=True)
        subprocess.run(
            ["git", "config", "user.email", "benchmark@example.com"],
            cwd=root,
            check=True,
        )
        subprocess.run(
            ["git", "config", "user.name", "Benchmark"], cwd=root, check=True
        )
        subprocess.run(
            ["git", "config", "core.autocrlf", "false"], cwd=root, check=True
        )
        subprocess.run(["git", "add", "."], cwd=root, check=True)
        subprocess.run(["git", "commit", "-qm", "baseline"], cwd=root, check=True)
        (root / "src" / "group_0.py").write_text("VALUE = 99\n", encoding="utf-8")
        full_cmd = [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "tests",
        ]
        # Selection currently falls back: measure the real static selection overhead.
        selection_cmd = [
            sys.executable,
            "-c",
            "from pathlib import Path; from catch.selection.advanced import intelligent_select; "
            'd=intelligent_select(Path.cwd(), mode="optimized"); '
            "assert d.selection.fallback and not d.excluded_nodes",
        ]
        run(full_cmd, root)
        run(selection_cmd, root)
        full: list[float] = []
        fallback: list[float] = []
        analysis: list[float] = []
        for _ in range(args.repetitions):
            full.append(run(full_cmd, root))
            start = time.perf_counter()
            a = run(selection_cmd, root)
            analysis.append(a)
            run(full_cmd, root)
            fallback.append(time.perf_counter() - start)
        report = {
            "kind": "full-suite-fallback-only",
            "optimization_enabled": False,
            "safe_exclusions": 0,
            "tests": args.tests,
            "repetitions": args.repetitions,
            "platform": platform.platform(),
            "python": sys.version,
            "pytest": subprocess.run(
                [sys.executable, "-m", "pytest", "--version"],
                capture_output=True,
                text=True,
            ).stdout.strip(),
            "full_seconds": full,
            "fallback_total_seconds": fallback,
            "selection_analysis_seconds": analysis,
            "median_full_seconds": statistics.median(full),
            "median_fallback_seconds": statistics.median(fallback),
            "median_analysis_seconds": statistics.median(analysis),
            "full_stddev_seconds": statistics.stdev(full),
            "fallback_stddev_seconds": statistics.stdev(fallback),
            "measured_speedup": statistics.median(full) / statistics.median(fallback),
            "limitations": "No optimized exclusions; this measures conservative fallback overhead, not an optimization.",
        }
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
