"""Reproducible, real Phase 5-11 benchmark on a generated temporary repository.

This script measures actual CATCH operations (static Forge generation, pytest
execution and Sentinel ingestion, bounded snapshot mutation testing, FakeProvider
AI task validation, unified Verify with coverage, and HTML report rendering) on
a deterministic synthetic Python repository. It is a reproduction aid, not a
general performance claim about arbitrary repositories.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from catch import __version__
from catch.forge import generate_module, source_modules
from catch.intelligence import AITask, FakeProvider, run_ai_task
from catch.mutator import run_mutation
from catch.report import html_report
from catch.runtime.backends.local import LocalBackend
from catch.sentinel import ingest_pytest_result
from catch.testing.pytest_adapter import run_pytest
from catch.verify import VerifyOptions, run_verification

_PYTEST_ARGS = ("-q", "-p", "no:cacheprovider")
_MODULES = 8


def _timed[T](action: Callable[[], T]) -> tuple[T, float]:
    start = time.perf_counter()
    result = action()
    return result, time.perf_counter() - start


def _build_fixture(root: Path) -> None:
    for index in range(_MODULES):
        name = f"module_{index}"
        threshold = index + 2
        (root / f"{name}.py").write_text(
            f"def add_{index}(a: int, b: int) -> int:\n"
            '    """Add two integers.\n\n'
            f"    >>> add_{index}(2, 3)\n"
            f"    {2 + 3}\n"
            '    """\n'
            "    return a + b\n\n"
            f"def classify_{index}(value: int) -> str:\n"
            f"    if value > {threshold}:\n"
            '        return "high"\n'
            '    return "low"\n',
            encoding="utf-8",
            newline="\n",
        )
        (root / f"test_{name}.py").write_text(
            f"from {name} import add_{index}, classify_{index}\n\n"
            f"def test_add_{index}():\n"
            f"    assert add_{index}(2, 3) == 5\n\n"
            f"def test_classify_{index}_boundary():\n"
            f'    assert classify_{index}({threshold + 1}) == "high"\n'
            f'    assert classify_{index}({threshold}) == "low"\n',
            encoding="utf-8",
            newline="\n",
        )


def _median(values: list[float]) -> float:
    return round(statistics.median(values), 6)


def run_benchmark(iterations: int) -> dict[str, Any]:
    if iterations < 1:
        raise ValueError("iterations must be positive")
    backend = LocalBackend()
    with tempfile.TemporaryDirectory(prefix="catch-phase5-11-benchmark-") as temp:
        root = Path(temp).resolve()
        _build_fixture(root)
        modules = source_modules(root)
        if len(modules) != _MODULES:
            raise RuntimeError("fixture discovery mismatch")

        forge_runs: list[dict[str, Any]] = []
        for _ in range(iterations):
            generated, seconds = _timed(
                lambda: [generate_module(root, module) for module in modules]
            )
            forge_runs.append(
                {
                    "seconds": round(seconds, 6),
                    "modules": len(generated),
                    "candidates": sum(len(item.candidates) for item in generated),
                    "unsupported": sum(len(item.unsupported) for item in generated),
                    "syntax_valid": all(item.syntax_valid for item in generated),
                }
            )

        sentinel_runs: list[dict[str, Any]] = []
        for _ in range(iterations):
            result, execution_seconds = _timed(
                lambda: run_pytest(
                    backend,
                    root,
                    args=_PYTEST_ARGS,
                    trusted_local=True,
                    python_executable=sys.executable,
                )
            )
            report, ingest_seconds = _timed(
                lambda value=result: ingest_pytest_result(value)
            )
            sentinel_runs.append(
                {
                    "execution_seconds": round(execution_seconds, 6),
                    "ingest_seconds": round(ingest_seconds, 6),
                    "passed": report.summary.get("passed", 0),
                    "failed": report.summary.get("failed", 0),
                    "diagnostics": len(report.items),
                    "groups": len(report.groups),
                    "report_complete": report.report_complete,
                }
            )

        intelligence_runs: list[dict[str, Any]] = []
        for _ in range(iterations):
            provider = FakeProvider()
            suggestions, seconds = _timed(
                lambda selected=provider: [
                    run_ai_task(
                        AITask.EXPLAIN_FAILURE,
                        selected,
                        context=json.dumps(
                            {
                                "summary": {"failed": 0, "passed": _MODULES * 2},
                                "note": "benchmark context",
                            }
                        ),
                    )
                    for _ in range(10)
                ]
            )
            intelligence_runs.append(
                {
                    "seconds": round(seconds, 6),
                    "tasks": len(suggestions),
                    "provider": provider.name,
                    "deterministic": all(
                        item.to_dict()["status"] == "unverified-suggestion"
                        for item in suggestions
                    ),
                }
            )

        verify_runs: list[dict[str, Any]] = []
        verify_payload: dict[str, Any] = {}
        for _ in range(iterations):
            options = VerifyOptions(
                enable_coverage=True,
                source=".",
                min_coverage=0.0,
                pytest_args=("-p", "no:cacheprovider"),
                trusted_local=True,
                python_executable=sys.executable,
                timeout_seconds=120.0,
            )
            verification, seconds = _timed(
                lambda selected=options: run_verification(
                    backend, root, options=selected
                )
            )
            verify_payload = verification.to_dict()
            verify_runs.append(
                {
                    "seconds": round(seconds, 6),
                    "overall": verification.overall.value,
                    "stages": {
                        stage.name: stage.status.value for stage in verification.stages
                    },
                    "coverage_percent": (
                        verification.stage("coverage").data.get("percent")
                        if verification.stage("coverage") is not None
                        else None
                    ),
                }
            )

        report_runs: list[dict[str, Any]] = []
        for _ in range(iterations):
            rendered, seconds = _timed(
                lambda payload=verify_payload: html_report(payload)
            )
            report_runs.append(
                {
                    "seconds": round(seconds, 6),
                    "html_bytes": len(rendered.encode("utf-8")),
                    "contains_script_tag": "<script" in rendered.lower(),
                }
            )

        mutation, mutation_seconds = _timed(
            lambda: run_mutation(
                backend,
                root,
                files=("module_0.py",),
                max_mutants=6,
                max_per_file=6,
                timeout_seconds=60.0,
                trusted_local=True,
                python_executable=sys.executable,
                baseline_args=_PYTEST_ARGS,
                extra_args=("-p", "no:cacheprovider"),
            )
        )
        mutation_run = {
            "seconds": round(mutation_seconds, 6),
            "baseline_ok": mutation.baseline_ok,
            "score": mutation.score,
            "counts": mutation.counts,
            "total_collected": mutation.total_collected,
            "original_preserved": mutation.original_preserved,
            "workspace_cleaned": mutation.workspace_cleaned,
            "budget": {"max_mutants": 6, "max_per_file": 6, "timeout_seconds": 60.0},
        }

    summary = {
        "forge": {
            "median_seconds": _median([run["seconds"] for run in forge_runs]),
            "candidates": forge_runs[0]["candidates"],
            "unsupported": forge_runs[0]["unsupported"],
        },
        "sentinel": {
            "median_execution_seconds": _median(
                [run["execution_seconds"] for run in sentinel_runs]
            ),
            "median_ingest_seconds": _median(
                [run["ingest_seconds"] for run in sentinel_runs]
            ),
            "passed": sentinel_runs[0]["passed"],
            "diagnostics": sentinel_runs[0]["diagnostics"],
        },
        "intelligence_fake_provider": {
            "median_seconds_for_10_tasks": _median(
                [run["seconds"] for run in intelligence_runs]
            ),
            "deterministic": intelligence_runs[0]["deterministic"],
        },
        "verify_coverage": {
            "median_seconds": _median([run["seconds"] for run in verify_runs]),
            "overall": verify_runs[0]["overall"],
            "coverage_percent": verify_runs[0]["coverage_percent"],
        },
        "report_html": {
            "median_seconds": _median([run["seconds"] for run in report_runs]),
            "html_bytes": report_runs[0]["html_bytes"],
        },
        "mutation": mutation_run,
    }
    return {
        "scope": (
            "deterministic synthetic repository fixture; local backend; "
            "bounded budgets; measured on the host recorded below"
        ),
        "environment": {
            "catch_version": __version__,
            "python_version": platform.python_version(),
            "platform": platform.platform(),
            "processor": platform.processor(),
            "cpu_count": os.cpu_count(),
            "backend": backend.name,
            "python_executable": sys.executable,
        },
        "fixture": {
            "modules": _MODULES,
            "functions_per_module": 2,
            "tests_per_module": 2,
            "deterministic": True,
        },
        "iterations": iterations,
        "runs": {
            "forge": forge_runs,
            "sentinel": sentinel_runs,
            "intelligence_fake_provider": intelligence_runs,
            "verify_coverage": verify_runs,
            "report_html": report_runs,
            "mutation": [mutation_run],
        },
        "summary": summary,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=3)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parent / "phase5-11-benchmark.json",
    )
    args = parser.parse_args()
    result = run_benchmark(args.iterations)
    args.output.write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(json.dumps(result["summary"], indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
