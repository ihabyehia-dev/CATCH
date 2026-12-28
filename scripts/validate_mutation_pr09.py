"""Validate mutation correctness on copies of local realistic fixtures.

The fixtures are copied into temporary directories before execution; original
files are hashed before and after to prove they remain untouched.

Run with the project interpreter:
    python scripts/validate_mutation_pr09.py
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from catch.mutator.engine import run_mutation
from catch.runtime.backends.local import LocalBackend
from catch.verify import VerifyOptions, run_verification

_REPO_ROOT = Path(__file__).resolve().parents[1]
_PYTEST_ARGS = ("-q", "-p", "no:cacheprovider")


def _fixture_digest(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if not path.is_file() or any(
            part in ("__pycache__", ".pytest_cache")
            for part in path.relative_to(root).parts
        ):
            continue
        digest.update(path.relative_to(root).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def _copy_fixture(source: Path, destination: Path) -> None:
    for name in ("src", "tests"):
        shutil.copytree(
            source / name,
            destination / name,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"),
        )
    if (source / "pytest.ini").is_file():
        shutil.copy2(source / "pytest.ini", destination / "pytest.ini")


def _stage_summary(report: Any) -> dict[str, Any]:
    stages = {}
    for stage in report.stages:
        data = stage.data
        entry: dict[str, Any] = {"status": stage.status.value}
        if stage.name == "execution":
            entry["counts"] = data.get("counts")
        if stage.name == "coverage":
            entry["percent"] = data.get("percent")
            entry["sources"] = data.get("sources")
            entry["files"] = [item.get("path") for item in data.get("files", [])]
        if stage.name == "mutation":
            entry["score"] = data.get("score")
            entry["counts"] = data.get("counts")
            entry["original_preserved"] = data.get("original_preserved")
            entry["workspace_cleaned"] = data.get("workspace_cleaned")
            entry["selection_mode"] = data.get("selection_mode")
        stages[stage.name] = entry
    return {
        "overall": report.overall.value,
        "complete": report.complete,
        "stages": stages,
        "gates": {
            gate.name: {"passed": gate.passed, "observed": gate.observed}
            for gate in report.gates
        },
    }


def _run_live_verify(fixture: Path) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="catch-pr09-live-") as folder:
        root = Path(folder)
        _copy_fixture(fixture, root)
        options = VerifyOptions(
            enable_coverage=True,
            enable_mutation=True,
            mutation_max_mutants=20,
            mutation_max_files=10,
            mutation_timeout_seconds=60.0,
            pytest_args=_PYTEST_ARGS,
            trusted_local=True,
            python_executable=sys.executable,
            timeout_seconds=120.0,
        )
        start = time.perf_counter()
        report = run_verification(LocalBackend(), root, options=options)
        elapsed = time.perf_counter() - start
        summary = _stage_summary(report)
        summary["seconds"] = round(elapsed, 3)
        summary["options"] = {
            "enable_coverage": True,
            "enable_mutation": True,
            "mutation_max_mutants": 20,
            "mutation_max_per_file": 10,
            "mutation_max_files": 10,
            "mutation_timeout_seconds": 60.0,
            "pytest_args": list(_PYTEST_ARGS),
        }
        if summary["overall"] != "passed" or not summary["complete"]:
            raise RuntimeError(f"Live fixture verification did not pass: {summary}")
        mutation = summary["stages"]["mutation"]
        if mutation["score"] != 100.0:
            raise RuntimeError(f"Live fixture mutation score unexpected: {mutation}")
        if not mutation["original_preserved"] or not mutation["workspace_cleaned"]:
            raise RuntimeError("Live fixture workspace invariants failed")
        return summary


def _run_stress_compare(fixture: Path) -> dict[str, Any]:
    def run_once(select_tests: bool) -> tuple[float, Any]:
        with tempfile.TemporaryDirectory(prefix="catch-pr09-stress-") as folder:
            root = Path(folder)
            _copy_fixture(fixture, root)
            before = _fixture_digest(root)
            start = time.perf_counter()
            report = run_mutation(
                LocalBackend(),
                root,
                files=("src/orders.py",),
                max_mutants=18,
                max_per_file=18,
                trusted_local=True,
                python_executable=sys.executable,
                baseline_args=_PYTEST_ARGS,
                select_tests=select_tests,
            )
            elapsed = time.perf_counter() - start
            if _fixture_digest(root) != before:
                raise RuntimeError("Temporary fixture copy was modified")
            if (
                not report.baseline_ok
                or not report.original_preserved
                or not report.workspace_cleaned
            ):
                raise RuntimeError(f"Stress mutation invariants failed: {report.error}")
            return elapsed, report

    full_seconds, full = run_once(False)
    selected_seconds, selected = run_once(True)
    full_statuses = [item.status.value for item in full.results]
    selected_statuses = [item.status.value for item in selected.results]
    if full_statuses != selected_statuses:
        raise RuntimeError("Full and selected mutation statuses differ")
    if full.counts != selected.counts or full.score != selected.score:
        raise RuntimeError("Full and selected mutation counts or scores differ")
    return {
        "budget": {"max_mutants": 18, "max_per_file": 18},
        "full": {
            "seconds": round(full_seconds, 3),
            "counts": full.counts,
            "score": full.score,
            "statuses": full_statuses,
            "total_collected": full.total_collected,
            "truncated_sites": full.truncated_sites,
            "unsupported_constructs": full.unsupported_constructs,
            "original_preserved": full.original_preserved,
            "workspace_cleaned": full.workspace_cleaned,
        },
        "selected": {
            "seconds": round(selected_seconds, 3),
            "counts": selected.counts,
            "score": selected.score,
            "statuses": selected_statuses,
            "selection_mode": selected.selection_mode,
            "selected_mutants": selected.selected_mutants,
            "fallback_mutants": selected.fallback_mutants,
            "selection_reasons": list(selected.selection_reasons),
            "original_preserved": selected.original_preserved,
            "workspace_cleaned": selected.workspace_cleaned,
        },
        "equivalent_semantics": True,
    }


def _run_stress_verify(fixture: Path) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="catch-pr09-stress-verify-") as folder:
        root = Path(folder)
        _copy_fixture(fixture, root)
        options = VerifyOptions(
            enable_coverage=True,
            enable_mutation=True,
            mutation_max_mutants=20,
            mutation_max_files=10,
            mutation_timeout_seconds=120.0,
            pytest_args=_PYTEST_ARGS,
            trusted_local=True,
            python_executable=sys.executable,
            timeout_seconds=180.0,
        )
        start = time.perf_counter()
        report = run_verification(LocalBackend(), root, options=options)
        elapsed = time.perf_counter() - start
        summary = _stage_summary(report)
        summary["seconds"] = round(elapsed, 3)
        summary["options"] = {
            "enable_coverage": True,
            "enable_mutation": True,
            "mutation_max_mutants": 20,
            "mutation_max_per_file": 10,
            "mutation_max_files": 10,
            "mutation_timeout_seconds": 120.0,
            "pytest_args": list(_PYTEST_ARGS),
        }
        return summary


def main() -> None:
    live = _REPO_ROOT / "CATCH_LIVE_TEST"
    stress = _REPO_ROOT / "CATCH_STRESS_TEST"
    digests_before = {
        "CATCH_LIVE_TEST": _fixture_digest(live),
        "CATCH_STRESS_TEST": _fixture_digest(stress),
    }
    report = {
        "fixtures": {
            "live": "CATCH_LIVE_TEST (src, tests, pytest.ini copied to temp)",
            "stress": "CATCH_STRESS_TEST (src, tests, pytest.ini copied to temp)",
            "original_sha256_before": digests_before,
        },
        "live_verify": _run_live_verify(live),
        "stress_mutation_compare": _run_stress_compare(stress),
        "stress_verify_bounded": _run_stress_verify(stress),
    }
    digests_after = {
        "CATCH_LIVE_TEST": _fixture_digest(live),
        "CATCH_STRESS_TEST": _fixture_digest(stress),
    }
    report["fixtures"]["original_sha256_after"] = digests_after
    report["fixtures"]["originals_untouched"] = digests_before == digests_after
    if digests_before != digests_after:
        raise RuntimeError("Original fixture directory was modified")
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
