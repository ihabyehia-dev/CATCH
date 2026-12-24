"""Five-run real pytest wall-clock comparison for a synthetic audited project."""

from __future__ import annotations

import json
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

from catch.selection.pytest_pure import run_pure_pytest


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="catch-phase4-") as directory:
        root = Path(directory)
        (root / "src").mkdir()
        (root / "tests").mkdir()
        for index in range(12):
            name = f"module{index}"
            (root / "src" / f"{name}.py").write_text(
                f"def value():\n    return {index}\n", encoding="utf-8"
            )
            (root / "tests" / f"test_{name}.py").write_text(
                f"from {name} import value\n\ndef test_{name}():\n    assert value() == {index}\n",
                encoding="utf-8",
            )
        git(root, "init")
        git(root, "config", "core.autocrlf", "false")
        git(root, "add", ".")
        git(
            root,
            "-c",
            "user.email=bench@example.org",
            "-c",
            "user.name=Benchmark",
            "commit",
            "-m",
            "baseline",
        )
        (root / "src" / "module0.py").write_text(
            "def value():\n    return 0\n", encoding="utf-8"
        )
        # Ensure Git sees a genuine modification while retaining passing semantics.
        (root / "src" / "module0.py").write_text(
            "def value():\n    return 0\n\n", encoding="utf-8"
        )
        results: dict[str, list[float]] = {"optimized": [], "full": []}
        for iteration in range(5):
            for mode in (
                (("optimized", True), ("full", False))
                if iteration % 2 == 0
                else (("full", False), ("optimized", True))
            ):
                label, optimized = mode
                started = time.perf_counter()
                result = run_pure_pytest(root, optimized=optimized)
                elapsed = time.perf_counter() - started
                if result.returncode != 0:
                    raise RuntimeError(
                        f"{label} failed: {result.status} {result.reasons} {result.stderr}"
                    )
                results[label].append(round(elapsed, 6))
        medians = {name: statistics.median(times) for name, times in results.items()}
        print(
            json.dumps(
                {
                    "runs_seconds": results,
                    "median_seconds": medians,
                    "speedup_full_over_optimized": round(
                        medians["full"] / medians["optimized"], 3
                    ),
                    "note": "Synthetic 12-test literal-only suite, real pytest process, includes startup",
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
