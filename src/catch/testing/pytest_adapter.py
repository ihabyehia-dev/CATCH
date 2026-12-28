
"""Pytest adapter, independent from CATCH's execution backends.

The child process emits a bounded, versioned JSON envelope on stdout. The
parent never interprets pytest's human-readable terminal output as test data.
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from catch.runtime.backends._snapshot import SnapshotCapability
from catch.runtime.backends.base import ExecutionBackend
from catch.runtime.backends.docker import DockerBackend
from catch.runtime.enums import ExecutionOutcome
from catch.runtime.models import ExecutionBudget, ExecutionRequest, ExecutionResult

_SCHEMA = 1
_START = "CATCH_PYTEST_REPORT_START_V1"
_END = "CATCH_PYTEST_REPORT_END_V1"
_INTERNAL_ERROR = "CATCH_PYTEST_INTERNAL_ERROR:"
_GENERIC_MISSING_REPORT = "No valid structured pytest report received"

# Runs inside the target interpreter. A plugin object is passed directly to
# pytest.main so the target does not need the CATCH package installed.
_CHILD = r"""
import json
import sys

START = "CATCH_PYTEST_REPORT_START_V1"
END = "CATCH_PYTEST_REPORT_END_V1"

class Collector:
    def __init__(self):
        self.results = {}

    def pytest_runtest_logreport(self, report):
        if report.when not in ("setup", "call", "teardown"):
            return
        item = self.results.setdefault(report.nodeid, {
            "nodeid": report.nodeid,
            "outcome": "passed",
            "duration_seconds": 0.0,
            "message": "",
        })
        item["duration_seconds"] += max(0.0, float(report.duration))
        wasxfail = getattr(report, "wasxfail", None)
        if report.failed:
            item["outcome"] = "failed" if report.when == "call" else "error"
            item["message"] = str(report.longrepr)[:4096]
        elif report.skipped:
            if wasxfail is not None:
                item["outcome"] = "xfail"
                item["message"] = str(wasxfail)[:4096]
            elif item["outcome"] == "passed":
                item["outcome"] = "skipped"
                item["message"] = str(report.longrepr)[:4096]
        elif report.passed and wasxfail is not None:
            item["outcome"] = "xpass"
            item["message"] = str(wasxfail)[:4096]

    def pytest_collectreport(self, report):
        if report.failed:
            key = "collection:" + str(report.nodeid)
            self.results[key] = {
                "nodeid": key, "outcome": "error",
                "duration_seconds": 0.0, "message": str(report.longrepr)[:4096],
            }

try:
    import pytest
except ImportError:
    print("CATCH_PYTEST_MISSING", file=sys.stderr)
    sys.exit(5)

collector = Collector()
try:
    code = int(pytest.main(sys.argv[1:], plugins=[collector]))
except BaseException as exc:
    # Do not emit exception messages, paths, or arbitrary exception text.
    # Use a fixed category for diagnostic reporting.
    category = "ValueError" if isinstance(exc, ValueError) else "internal error"
    print("CATCH_PYTEST_INTERNAL_ERROR: " + category, file=sys.stderr)
    sys.exit(6)

payload = {"schema_version": 1, "exit_code": code,
           "tests": list(collector.results.values())}
print("\n" + START)
print(json.dumps(payload, ensure_ascii=True, separators=(",", ":")))
print(END)
sys.exit(code)
"""


PYTEST_OUTCOMES = (
    "passed",
    "failed",
    "skipped",
    "error",
    "xfail",
    "xpass",
)


@dataclass(frozen=True, slots=True)
class TestCase:
    nodeid: str
    outcome: str
    duration_seconds: float
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "nodeid": self.nodeid,
            "outcome": self.outcome,
            "duration_seconds": self.duration_seconds,
            "message": self.message,
        }


@dataclass(frozen=True, slots=True)
class PytestResult:
    execution: ExecutionResult
    tests: tuple[TestCase, ...] = ()
    report_complete: bool = False
    error: str = ""

    @property
    def counts(self) -> dict[str, int]:
        counts = dict.fromkeys(PYTEST_OUTCOMES, 0)
        for test in self.tests:
            counts[test.outcome] += 1
        return counts

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": _SCHEMA,
            "framework": "pytest",
            "execution": self.execution.to_dict(),
            "report_complete": self.report_complete,
            "error": self.error,
            "counts": self.counts,
            "tests": [test.to_dict() for test in self.tests],
        }


def _decode(stdout: str) -> tuple[tuple[TestCase, ...], int] | None:
    # Normalize Windows CRLF and legacy CR before locating envelope markers.
    stdout = stdout.replace("\r\n", "\n").replace("\r", "\n")
    # Use the last complete envelope, not an arbitrary marker in test output.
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
        if not isinstance(data, dict) or data.get("schema_version") != _SCHEMA:
            return None
        code = data["exit_code"]
        records = data["tests"]
        if type(code) is not int or not isinstance(records, list):
            return None
        if len(records) > 100_000:
            return None
        tests: list[TestCase] = []
        for record in records:
            if not isinstance(record, dict):
                return None
            nodeid, outcome = record["nodeid"], record["outcome"]
            duration, message = record["duration_seconds"], record["message"]
            if (
                not isinstance(nodeid, str)
                or outcome not in PYTEST_OUTCOMES
                or type(duration) not in (int, float)
                or not 0 <= duration < float("inf")
                or not isinstance(message, str)
            ):
                return None
            tests.append(TestCase(nodeid, outcome, float(duration), message))
        return tuple(tests), code
    except (KeyError, ValueError, TypeError, OverflowError):
        return None


def _missing_report_error(execution: ExecutionResult) -> str:
    """Return a safe diagnostic without copying untrusted stderr."""
    stderr = execution.stderr

    if "CATCH_PYTEST_MISSING" in stderr:
        return "pytest is not installed in the execution environment"

    if _INTERNAL_ERROR in stderr:
        diagnostic = stderr.split(_INTERNAL_ERROR, 1)[1].strip()

        # Support both the new fixed-category format and the legacy
        # exception-repr format without exposing exception messages.
        if diagnostic == "ValueError" or diagnostic.startswith("ValueError("):
            category = "ValueError"
        else:
            category = "internal error"

        return (
            f"Pytest initialization failed ({category}); "
            "no structured report received"
        )

    return _GENERIC_MISSING_REPORT


def run_pytest(
    backend: ExecutionBackend,
    root: Path,
    *,
    args: tuple[str, ...] = (),
    budget: ExecutionBudget | None = None,
    trusted_local: bool = False,
    python_executable: str = "python",
    isolated_pytest: bool = False,
    snapshot_source: bool = False,
    snapshot_capability: SnapshotCapability | None = None,
) -> PytestResult:
    """Run pytest via an existing backend and collect per-test outcomes.

    Local execution requires explicit trust. Docker images must already contain
    pytest; CATCH does not install dependencies or enable network access.
    """
    if any("\x00" in arg for arg in args):
        raise ValueError("Invalid pytest argument")
    encoded = base64.b64encode(_CHILD.encode("utf-8")).decode("ascii")
    bootstrap = "import base64;exec(base64.b64decode('" + encoded + "'))"
    request = ExecutionRequest(
        root=root,
        argv=(python_executable, "-c", bootstrap, *args),
        budget=budget or ExecutionBudget(max_output_bytes=8_388_608),
        trusted_local=trusted_local,
        isolated_pytest=isolated_pytest,
        snapshot_source=snapshot_source,
    )
    if snapshot_capability is not None and isinstance(backend, DockerBackend):
        execution = backend._execute_prepared_snapshot(request, snapshot_capability)
    else:
        execution = backend.execute(request)
    if execution.output_truncated:
        return PytestResult(
            execution, error="Execution output truncated; report incomplete"
        )
    decoded = _decode(execution.stdout)
    if decoded is None:
        return PytestResult(execution, error=_missing_report_error(execution))
    tests, code = decoded
    if execution.exit_code != code:
        return PytestResult(execution, error="Pytest exit code does not match report")
    if execution.outcome not in (ExecutionOutcome.SUCCESS, ExecutionOutcome.FAILED):
        return PytestResult(execution, error="Execution did not complete normally")
    return PytestResult(execution, tests, True)
