"""CATCH Scope: bounded, structured baseline Python line coverage."""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from catch.runtime.backends.base import ExecutionBackend
from catch.runtime.enums import ExecutionOutcome
from catch.runtime.models import ExecutionBudget, ExecutionRequest, ExecutionResult

SCHEMA_VERSION = 1
_START = "CATCH_SCOPE_START_V1"
_END = "CATCH_SCOPE_END_V1"

# This script runs inside the chosen execution backend. It does not import CATCH.
# coverage uses in-memory storage, including inside read-only Docker containers.
_CHILD = r"""
import json
import sys
import os

START = "CATCH_SCOPE_START_V1"
END = "CATCH_SCOPE_END_V1"

try:
    import coverage
except ImportError:
    print("CATCH_SCOPE_MISSING_COVERAGE", file=sys.stderr)
    sys.exit(5)
try:
    import pytest
except ImportError:
    print("CATCH_SCOPE_MISSING_PYTEST", file=sys.stderr)
    sys.exit(5)

source = sys.argv[1]
args = sys.argv[2:]

class Collector:
    def __init__(self):
        self.results = {}
    def pytest_runtest_setup(self, item):
        cov.switch_context("test:" + item.nodeid)
    def pytest_runtest_call(self, item):
        cov.switch_context("test:" + item.nodeid)
    def pytest_runtest_teardown(self, item):
        cov.switch_context("test:" + item.nodeid)
    def pytest_runtest_logreport(self, report):
        if report.when not in ("setup", "call", "teardown"):
            return
        item = self.results.setdefault(report.nodeid, {
            "nodeid": report.nodeid, "outcome": "passed",
            "duration_seconds": 0.0, "message": ""})
        item["duration_seconds"] += max(0.0, float(report.duration))
        if report.failed:
            item["outcome"] = "failed" if report.when == "call" else "error"
            item["message"] = str(report.longrepr)[:4096]
        elif report.skipped and item["outcome"] == "passed":
            item["outcome"] = "skipped"
            item["message"] = str(report.longrepr)[:4096]
    def pytest_collectreport(self, report):
        if report.failed:
            key = "collection:" + str(report.nodeid)
            self.results[key] = {"nodeid": key, "outcome": "error",
                "duration_seconds": 0.0, "message": str(report.longrepr)[:4096]}

collector = Collector()
try:
    cov = coverage.Coverage(data_file=None, source=[source if os.path.isdir(source) else os.path.dirname(source) or "."], config_file=False)
    cov.start()
    try:
        code = int(pytest.main(["-p", "no:cacheprovider", *args], plugins=[collector]))
    finally:
        cov.stop()
    files = []
    for filename in sorted(cov.get_data().measured_files()):
        try:
            _name, statements, _excluded, missing, _missing_fmt = cov.analysis2(filename)
            relative = os.path.relpath(filename, os.getcwd())
            relative = relative.replace("\\", "/")
            if os.path.isfile(source) and relative != source.replace("\\", "/"):
                continue
            if relative == ".." or relative.startswith("../"):
                continue
            statements = sorted(set(statements))
            missing = sorted(set(missing))
            files.append({"path": relative, "executable_lines": statements,
                          "missing_lines": missing})
        except (coverage.CoverageException, OSError):
            raise
    contexts = {}
    data = cov.get_data()
    for filename in sorted(data.measured_files()):
        relative = os.path.relpath(filename, os.getcwd()).replace("\\", "/")
        if relative == ".." or relative.startswith("../"):
            continue
        for line, names in data.contexts_by_lineno(filename).items():
            for name in names:
                if name.startswith("test:"):
                    contexts.setdefault(name[5:], set()).add(relative)
    mapping = {key: sorted(value) for key, value in sorted(contexts.items())}
    payload = {"schema_version": 1, "exit_code": code, "test_files": mapping,
               "tests": list(collector.results.values()), "files": files}
    print("\n" + START)
    print(json.dumps(payload, ensure_ascii=True, separators=(",", ":")))
    print(END)
    sys.exit(code)
except Exception as exc:
    print("CATCH_SCOPE_INTERNAL_ERROR: " + repr(exc), file=sys.stderr)
    sys.exit(6)
"""


@dataclass(frozen=True, slots=True)
class CoverageFile:
    path: str
    executable_lines: tuple[int, ...]
    missing_lines: tuple[int, ...]

    @property
    def covered_lines(self) -> tuple[int, ...]:
        return tuple(sorted(set(self.executable_lines) - set(self.missing_lines)))

    @property
    def percent(self) -> float | None:
        if not self.executable_lines:
            return None
        return 100.0 * len(self.covered_lines) / len(self.executable_lines)

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "executable_lines": list(self.executable_lines),
            "covered_lines": list(self.covered_lines),
            "missing_lines": list(self.missing_lines),
            "percent": self.percent,
        }


@dataclass(frozen=True, slots=True)
class CoverageResult:
    execution: ExecutionResult
    files: tuple[CoverageFile, ...] = ()
    tests: tuple[dict[str, Any], ...] = ()
    report_complete: bool = False
    error: str = ""
    test_files: tuple[tuple[str, tuple[str, ...]], ...] = ()

    @property
    def percent(self) -> float | None:
        total = sum(len(f.executable_lines) for f in self.files)
        if not self.report_complete or total == 0:
            return None
        return 100.0 * sum(len(f.covered_lines) for f in self.files) / total

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "framework": "coverage.py",
            "execution": self.execution.to_dict(),
            "report_complete": self.report_complete,
            "error": self.error,
            "percent": self.percent,
            "files": [f.to_dict() for f in self.files],
            "tests": list(self.tests),
            "test_files": {k: list(v) for k, v in self.test_files},
        }


def _decode(
    stdout: str,
) -> (
    tuple[
        tuple[CoverageFile, ...],
        tuple[dict[str, Any], ...],
        int,
        tuple[tuple[str, tuple[str, ...]], ...],
    ]
    | None
):
    stdout = stdout.replace("\r\n", "\n").replace("\r", "\n")
    end = stdout.rfind("\n" + _END)
    if end < 0:
        return None
    start = stdout.rfind("\n" + _START + "\n", 0, end)
    if start < 0:
        return None
    raw = stdout[start + len(_START) + 2 : end]
    if len(raw) > 8_000_000:
        return None
    try:
        data = json.loads(raw)
        if (
            not isinstance(data, dict)
            or type(data.get("schema_version")) is not int
            or data["schema_version"] != SCHEMA_VERSION
        ):
            return None
        code, records, tests = data["exit_code"], data["files"], data["tests"]
        if (
            type(code) is not int
            or not isinstance(records, list)
            or len(records) > 100_000
            or not isinstance(tests, list)
            or len(tests) > 100_000
        ):
            return None
        files = []
        paths = set()
        for record in records:
            if not isinstance(record, dict):
                return None
            path, executable, missing = (
                record["path"],
                record["executable_lines"],
                record["missing_lines"],
            )
            if (
                not isinstance(path, str)
                or not path
                or path.startswith("/")
                or "\\" in path
                or any(part in ("", ".", "..") for part in path.split("/"))
                or ":" in path
                or path in paths
            ):
                return None
            paths.add(path)
            if (
                not isinstance(executable, list)
                or not isinstance(missing, list)
                or len(executable) > 1_000_000
                or len(missing) > 1_000_000
            ):
                return None
            if any(type(n) is not int or n <= 0 for n in executable + missing):
                return None
            if (
                len(set(executable)) != len(executable)
                or len(set(missing)) != len(missing)
                or not set(missing) <= set(executable)
            ):
                return None
            files.append(
                CoverageFile(path, tuple(sorted(executable)), tuple(sorted(missing)))
            )
        for test in tests:
            if (
                not isinstance(test, dict)
                or not isinstance(test.get("nodeid"), str)
                or test.get("outcome") not in ("passed", "failed", "skipped", "error")
                or type(test.get("duration_seconds")) not in (int, float)
                or not 0 <= test["duration_seconds"] < float("inf")
                or not isinstance(test.get("message"), str)
            ):
                return None
        mapping = data.get("test_files", {})
        if not isinstance(mapping, dict) or len(mapping) > 100_000:
            return None
        mapped = []
        for node, paths in sorted(mapping.items()):
            if (
                not isinstance(node, str)
                or not node
                or not isinstance(paths, list)
                or len(paths) > 100_000
            ):
                return None
            if any(
                not isinstance(path, str)
                or not path
                or path.startswith("/")
                or ":" in path
                or "\\" in path
                or any(part in ("", ".", "..") for part in path.split("/"))
                for path in paths
            ):
                return None
            mapped.append((node, tuple(sorted(set(paths)))))
        return tuple(files), tuple(tests), code, tuple(mapped)
    except (ValueError, TypeError, KeyError, OverflowError):
        return None


def run_coverage(
    backend: ExecutionBackend,
    root: Path,
    *,
    source: str = ".",
    args: tuple[str, ...] = (),
    budget: ExecutionBudget | None = None,
    trusted_local: bool = False,
    python_executable: str = "python",
) -> CoverageResult:
    """Collect baseline line coverage; only trusted_local=True permits local execution."""
    if (
        not source
        or source.startswith(("/", "\\"))
        or ":" in source
        or any(part == ".." for part in source.replace("\\", "/").split("/"))
    ):
        raise ValueError("Coverage source must be within the workspace")
    if any("\x00" in arg for arg in args):
        raise ValueError("Invalid pytest argument")
    encoded = base64.b64encode(_CHILD.encode("utf-8")).decode("ascii")
    bootstrap = "import base64;exec(base64.b64decode('" + encoded + "'))"
    request = ExecutionRequest(
        root=root,
        argv=(python_executable, "-c", bootstrap, source, *args),
        budget=budget or ExecutionBudget(max_output_bytes=8_388_608),
        trusted_local=trusted_local,
    )
    execution = backend.execute(request)
    if execution.output_truncated:
        return CoverageResult(
            execution, error="Execution output truncated; coverage incomplete"
        )
    decoded = _decode(execution.stdout)
    if decoded is None:
        if "CATCH_SCOPE_MISSING_COVERAGE" in execution.stderr:
            error = "coverage.py is not installed in the execution environment"
        elif "CATCH_SCOPE_MISSING_PYTEST" in execution.stderr:
            error = "pytest is not installed in the execution environment"
        else:
            error = "No valid structured coverage report received"
        return CoverageResult(execution, error=error)
    files, tests, code, test_files = decoded
    if execution.exit_code != code:
        return CoverageResult(execution, error="Coverage report exit code mismatch")
    if execution.outcome not in (ExecutionOutcome.SUCCESS, ExecutionOutcome.FAILED):
        return CoverageResult(execution, error="Execution did not complete normally")
    return CoverageResult(execution, files, tests, True, test_files=test_files)
