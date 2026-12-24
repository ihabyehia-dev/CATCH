"""Reproducible micro-domain benchmark: literal evaluator vs pytest.

This is not a benchmark of arbitrary pytest suites or Phase 3 execution.
"""

from __future__ import annotations

import json
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

from catch.selection.pure import run_pure_selection


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="catch-pure-benchmark-") as temp:
        root = Path(temp)
        (root / "src").mkdir()
        (root / "tests").mkdir()
        for i in range(12):
            name = f"module{i}"
            (root / "src" / f"{name}.py").write_text(
                f"def value():\n    return {i}\n", newline="\n"
            )
            (root / "tests" / f"test_{name}.py").write_text(
                f"from {name} import value\n\ndef test_{name}():\n    assert value() == {i}\n",
                newline="\n",
            )
        git(root, "init")
        git(root, "config", "core.autocrlf", "false")
        git(root, "config", "core.safecrlf", "false")
        git(
            root,
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.org",
            "add",
            ".",
        )
        git(
            root,
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.org",
            "commit",
            "-m",
            "base",
        )
        (root / "src" / "module0.py").write_text(
            "def value():\n    return 999\n", newline="\n"
        )
        records = []
        for scenario in ("eligible", "fallback-config"):
            config = root / "pytest.ini"
            if scenario == "fallback-config":
                config.write_text("[pytest]\n", newline="\n")
            for iteration in range(5):
                start = time.perf_counter()
                optimized = run_pure_selection(root)
                opt_seconds = time.perf_counter() - start
                start = time.perf_counter()
                full = run_pure_selection(root, optimized=False)
                full_seconds = time.perf_counter() - start
                pytest_seconds = None
                pytest_exit_code = None
                pytest_output = "not run: evaluator microbenchmark only"
                records.append(
                    {
                        "scenario": scenario,
                        "iteration": iteration + 1,
                        "optimized_seconds": opt_seconds,
                        "full_evaluator_seconds": full_seconds,
                        "pytest_seconds": pytest_seconds,
                        "status": optimized.status,
                        "selected": len(optimized.selected),
                        "excluded": len(optimized.excluded),
                        "failed": list(optimized.failed),
                        "full_failed": list(full.failed),
                        "pytest_exit_code": pytest_exit_code,
                        "pytest_output": pytest_output,
                    }
                )
            config.unlink(missing_ok=True)
        summaries = {}
        for scenario in ("eligible", "fallback-config"):
            subset = [r for r in records if r["scenario"] == scenario]
            med_opt = statistics.median(r["optimized_seconds"] for r in subset)
            med_full = statistics.median(r["full_evaluator_seconds"] for r in subset)
            med_pytest = None
            summaries[scenario] = {
                "median_optimized_seconds": med_opt,
                "median_full_evaluator_seconds": med_full,
                "median_pytest_seconds": med_pytest,
                "evaluator_speedup": med_full / med_opt if med_opt else None,
                "pytest_to_evaluator_ratio": None,
                "excluded": subset[0]["excluded"],
                "status": subset[0]["status"],
            }
        result = {
            "scope": "literal-only AST evaluator; not arbitrary pytest",
            "runs": records,
            "summary": summaries,
        }
        output = Path(__file__).resolve().parent / "phase4-pure-benchmark.json"
        output.write_text(json.dumps(result, indent=2), encoding="utf-8", newline="\n")
        print(json.dumps(summaries, indent=2))


if __name__ == "__main__":
    main()
