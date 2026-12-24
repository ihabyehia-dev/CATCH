"""Validated per-test execution evidence; never use aggregate coverage to exclude tests."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any

from catch.scope.coverage import CoverageResult

VERSION = 1
MAX_BYTES = 8_000_000


def fingerprint(root: Path, *, stable_only: bool = False) -> str:
    """Hash all relevant workspace files; symlinks invalidate the evidence."""
    digest = hashlib.sha256()
    count = 0
    for path in sorted(root.rglob("*")):
        if any(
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
            for part in path.relative_to(root).parts
        ):
            continue
        if path.is_symlink():
            raise ValueError("Symlink prevents reliable mapping fingerprint")
        if not path.is_file():
            continue
        if (
            stable_only
            and path.suffix == ".py"
            and path.name != "conftest.py"
            and ("src" in path.relative_to(root).parts)
            and ("tests" not in path.relative_to(root).parts)
            and not path.name.startswith("test_")
        ):
            continue
        count += 1
        if count > 100_000 or path.stat().st_size > MAX_BYTES:
            raise ValueError("Workspace exceeds mapping fingerprint limits")
        relative = path.relative_to(root).as_posix()
        digest.update(relative.encode("utf-8", "surrogateescape") + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def build_evidence(root: Path, result: CoverageResult) -> dict[str, Any]:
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


def write_evidence(path: Path, evidence: dict[str, Any]) -> None:
    """Write outside the workspace; refuse symlink destination."""
    if path.is_symlink() or not path.parent.is_dir():
        raise ValueError("Unsafe evidence destination")
    payload = json.dumps(evidence, sort_keys=True, separators=(",", ":"))
    if len(payload.encode()) > MAX_BYTES:
        raise ValueError("Evidence too large")
    descriptor, temp = tempfile.mkstemp(prefix=".catch-evidence-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def load_evidence(path: Path) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise ValueError("Evidence unavailable or unsafe")
    data = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(data, dict)
        or data.get("schema_version") != VERSION
        or data.get("complete") is not True
        or not isinstance(data.get("fingerprint"), str)
    ):
        raise ValueError("Invalid evidence schema")
    if "stable_fingerprint" in data and (
        not isinstance(data["stable_fingerprint"], str)
        or len(data["stable_fingerprint"]) != 64
    ):
        raise ValueError("Invalid stable fingerprint")
    tests = data.get("tests")
    if not isinstance(tests, dict) or not tests or len(tests) > 100_000:
        raise ValueError("Invalid evidence tests")
    for name, record in tests.items():
        if not isinstance(name, str) or not name or not isinstance(record, dict):
            raise ValueError("Invalid test entry")
        paths = record.get("files")
        duration = record.get("duration_seconds")
        if (
            not isinstance(paths, list)
            or len(paths) > 100_000
            or any(
                not isinstance(p, str)
                or not p
                or p.startswith("/")
                or "\\" in p
                or ":" in p
                or any(part in ("", ".", "..") for part in p.split("/"))
                for p in paths
            )
        ):
            raise ValueError("Invalid coverage paths")
        if not isinstance(duration, (int, float)) or isinstance(duration, bool):
            raise ValueError("Invalid test duration")
        if not 0 <= duration < float("inf"):
            raise ValueError("Invalid test duration")
    return data
