"""Structured, deterministic failure diagnostics for test execution results.

Sentinel separates observed execution facts from inferred explanations.  It
only parses bounded, already-collected text and never imports or executes the
tested project.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from catch.runtime.enums import ExecutionOutcome
from catch.runtime.models import ExecutionResult
from catch.scope.coverage import CoverageResult
from catch.testing.pytest_adapter import PytestResult

SENTINEL_SCHEMA_VERSION = 1
MAX_MESSAGE_CHARS = 1200
MAX_FRAMES = 20
MAX_ITEMS = 5000
MAX_REPORT_BYTES = 8_000_000

_FRAME_RE = re.compile(r"^([^\s].*?\.py):(\d+): in (.+)$")
_LOCATION_RE = re.compile(r"^([^\s].*?\.py):(\d+):\s*(.+)$")
_EXCEPTION_RE = re.compile(
    r"^(?:E\s+)?([A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception|Exit|Interrupt|Warning)?)(?::\s*(.*))?$"
)
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class FailureCategory(StrEnum):
    ASSERTION_FAILURE = "assertion-failure"
    RUNTIME_EXCEPTION = "runtime-exception"
    IMPORT_ERROR = "import-error"
    COLLECTION_ERROR = "collection-error"
    TIMEOUT = "timeout"
    PROCESS_CRASH = "process-crash"
    INFRASTRUCTURE_ERROR = "infrastructure-error"
    INCOMPLETE_REPORT = "incomplete-report"


@dataclass(frozen=True, slots=True)
class TracebackFrame:
    file: str
    line: int
    function: str

    def to_dict(self) -> dict[str, Any]:
        return {"file": self.file, "line": self.line, "function": self.function}


@dataclass(frozen=True, slots=True)
class DiagnosticItem:
    test_id: str
    category: FailureCategory
    exception_type: str
    message: str
    location: str | None
    frames: tuple[TracebackFrame, ...]
    observed: tuple[str, ...]
    inferred: tuple[str, ...]
    group_key: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "test_id": self.test_id,
            "category": self.category.value,
            "exception_type": self.exception_type,
            "message": self.message,
            "location": self.location,
            "frames": [frame.to_dict() for frame in self.frames],
            "observed": list(self.observed),
            "inferred": list(self.inferred),
            "group_key": self.group_key,
        }


@dataclass(frozen=True, slots=True)
class DiagnosticGroup:
    key: str
    category: FailureCategory
    exception_type: str
    location: str | None
    count: int
    tests: tuple[str, ...]
    observed: tuple[str, ...]
    inferred: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "category": self.category.value,
            "exception_type": self.exception_type,
            "location": self.location,
            "count": self.count,
            "tests": list(self.tests),
            "observed": list(self.observed),
            "inferred": list(self.inferred),
        }


@dataclass(frozen=True, slots=True)
class DiagnosticReport:
    execution_outcome: str
    exit_code: int | None
    backend: str
    report_complete: bool
    error: str
    summary: dict[str, int]
    items: tuple[DiagnosticItem, ...]
    groups: tuple[DiagnosticGroup, ...]
    observations: tuple[str, ...]
    inferences: tuple[str, ...]

    @property
    def has_failures(self) -> bool:
        return bool(self.items)

    @property
    def has_infrastructure_error(self) -> bool:
        return any(
            item.category is FailureCategory.INFRASTRUCTURE_ERROR for item in self.items
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": SENTINEL_SCHEMA_VERSION,
            "framework": "pytest",
            "execution": {
                "outcome": self.execution_outcome,
                "exit_code": self.exit_code,
                "backend": self.backend,
            },
            "report_complete": self.report_complete,
            "error": self.error,
            "summary": dict(sorted(self.summary.items())),
            "items": [item.to_dict() for item in self.items],
            "groups": [group.to_dict() for group in self.groups],
            "observations": list(self.observations),
            "inferences": list(self.inferences),
        }


def _clean(value: str, limit: int = MAX_MESSAGE_CHARS) -> str:
    cleaned = _CONTROL_RE.sub("", value.replace("\r\n", "\n").replace("\r", "\n"))
    if len(cleaned) > limit:
        return cleaned[:limit] + "\n...[truncated]"
    return cleaned


def _parse_message(message: str) -> tuple[str, tuple[TracebackFrame, ...]]:
    text = _clean(message, 200_000)
    frames: list[TracebackFrame] = []
    exception_type = ""
    for raw_line in text.splitlines()[:4000]:
        line = raw_line.strip()
        frame_match = _FRAME_RE.match(line)
        if frame_match and len(frames) < MAX_FRAMES:
            frames.append(
                TracebackFrame(
                    frame_match.group(1).strip(),
                    int(frame_match.group(2)),
                    frame_match.group(3).strip()[:200],
                )
            )
            continue
        location_match = _LOCATION_RE.match(line)
        if location_match:
            file_name = location_match.group(1).strip()
            line_number = int(location_match.group(2))
            if len(frames) < MAX_FRAMES and not any(
                frame.file == file_name and frame.line == line_number
                for frame in frames
            ):
                frames.append(
                    TracebackFrame(
                        file_name,
                        line_number,
                        exception_type or location_match.group(3).strip()[:200],
                    )
                )
            continue
        candidate = line[2:].strip() if line.startswith("E ") else line
        if not candidate:
            continue
        if candidate.startswith("assert ") or candidate.startswith("AssertionError"):
            exception_type = "AssertionError"
            continue
        match = _EXCEPTION_RE.match(candidate)
        if match:
            token = match.group(1)
            if token.endswith(("Error", "Exception", "Exit", "Interrupt")):
                exception_type = token
    return exception_type, tuple(frames)


def _message_summary(message: str) -> str:
    lines = [line.strip() for line in _clean(message).splitlines() if line.strip()]
    tail = lines[-1] if lines else ""
    if tail.startswith("E "):
        tail = tail[2:].strip()
    return tail[:200]


def _location_for(
    nodeid: str, frames: tuple[TracebackFrame, ...]
) -> tuple[str | None, tuple[TracebackFrame, ...]]:
    test_file = nodeid.split("::", 1)[0]
    if not frames and test_file:
        return test_file, frames
    selected = None
    for frame in frames:
        normalized = frame.file.replace("\\", "/")
        if normalized.endswith(test_file.replace("\\", "/")):
            selected = f"{normalized}:{frame.line}"
    if selected is None and frames:
        last = frames[-1]
        selected = f"{last.file.replace(chr(92), '/')}:{last.line}"
    return selected, frames


def _classify_test(nodeid: str, outcome: str, message: str) -> DiagnosticItem:
    exception_type, frames = _parse_message(message)
    summary = _message_summary(message)
    location, frames = _location_for(nodeid, frames)
    observed: list[str] = [f"pytest reported outcome '{outcome}'"]
    inferred: list[str] = []
    is_collection = nodeid.startswith("collection:")
    lowered = message.lower()
    if "modulenotfounderror" in lowered or "importerror" in lowered:
        category = FailureCategory.IMPORT_ERROR
        exception_type = exception_type or (
            "ModuleNotFoundError" if "modulenotfounderror" in lowered else "ImportError"
        )
        observed.append("import failure text was present in the captured report")
        inferred.append(
            "A module could not be imported in the execution environment; the "
            "exact dependency or environment defect is not established here."
        )
    elif is_collection:
        category = FailureCategory.COLLECTION_ERROR
        exception_type = exception_type or "CollectionError"
        observed.append("collection report for the module failed")
        inferred.append(
            "pytest could not collect one or more tests from this module; "
            "the reported exception is the direct observation."
        )
    elif exception_type and exception_type != "AssertionError":
        category = FailureCategory.RUNTIME_EXCEPTION
        observed.append(f"exception type observed in report text: {exception_type}")
        inferred.append(
            "An exception reached the test boundary; this does not by itself "
            "prove the underlying root cause."
        )
    elif exception_type == "AssertionError" or outcome == "failed":
        category = FailureCategory.ASSERTION_FAILURE
        exception_type = "AssertionError"
        observed.append("assertion or failed call outcome was reported during call")
        inferred.append(
            "At least one assertion or call expectation did not hold for the "
            "executed inputs."
        )
    else:
        category = FailureCategory.RUNTIME_EXCEPTION
        exception_type = exception_type or "TestError"
        observed.append("pytest reported an error during setup, call or teardown")
        inferred.append(
            "The test raised an error outside a plain assertion failure; inspect "
            "the captured traceback for the concrete cause."
        )
    normalized = re.sub(r"\s+", " ", summary).lower()
    group_key = f"{category.value}|{exception_type}|{location or ''}|{normalized[:120]}"
    return DiagnosticItem(
        test_id=nodeid[:500],
        category=category,
        exception_type=exception_type,
        message=_clean(message),
        location=location,
        frames=frames,
        observed=tuple(observed),
        inferred=tuple(inferred),
        group_key=group_key,
    )


def _execution_item(
    category: FailureCategory,
    exception_type: str,
    message: str,
    observed: tuple[str, ...],
    inferred: tuple[str, ...],
) -> DiagnosticItem:
    return DiagnosticItem(
        test_id="<execution>",
        category=category,
        exception_type=exception_type,
        message=_clean(message),
        location=None,
        frames=(),
        observed=observed,
        inferred=inferred,
        group_key=f"{category.value}|{exception_type}||",
    )


def _build_groups(items: tuple[DiagnosticItem, ...]) -> tuple[DiagnosticGroup, ...]:
    buckets: dict[str, list[DiagnosticItem]] = {}
    for item in items:
        buckets.setdefault(item.group_key, []).append(item)
    groups: list[DiagnosticGroup] = []
    for key in sorted(buckets):
        bucket = buckets[key]
        first = bucket[0]
        tests = tuple(sorted({item.test_id for item in bucket}))[:500]
        groups.append(
            DiagnosticGroup(
                key=key,
                category=first.category,
                exception_type=first.exception_type,
                location=first.location,
                count=len(bucket),
                tests=tests,
                observed=tuple(
                    sorted({line for item in bucket for line in item.observed})
                ),
                inferred=tuple(
                    sorted({line for item in bucket for line in item.inferred})
                ),
            )
        )
    return tuple(groups)


def build_diagnostic_report(
    execution: ExecutionResult,
    tests: tuple[tuple[str, str, str], ...],
    *,
    report_complete: bool,
    error: str = "",
) -> DiagnosticReport:
    """Build a bounded diagnostic report from observed execution data.

    ``tests`` contains ``(nodeid, outcome, message)`` records.
    """
    if len(tests) > 100_000:
        tests = tests[:100_000]
    summary: Counter[str] = Counter()
    items: list[DiagnosticItem] = []
    observations: list[str] = []
    inferences: list[str] = []
    for nodeid, outcome, message in tests:
        summary[outcome] += 1
        if outcome in ("failed", "error") and len(items) < MAX_ITEMS:
            items.append(_classify_test(str(nodeid), str(outcome), str(message)))

    execution_observations = [
        f"execution outcome: {execution.outcome.value}",
        f"exit code: {execution.exit_code}",
        f"backend: {execution.backend or 'unknown'}",
        f"structured report complete: {report_complete}",
    ]
    observations.extend(execution_observations)
    outcome = execution.outcome
    if outcome is ExecutionOutcome.TIMEOUT:
        item = _execution_item(
            FailureCategory.TIMEOUT,
            "ExecutionTimeout",
            execution.stderr,
            ("execution outcome was timeout",),
            (
                "The run exceeded its configured time budget; a slow or blocked "
                "test is possible but not identified.",
            ),
        )
        items.insert(0, item)
        observations.append("timeout was enforced by the execution backend")
    elif outcome in (
        ExecutionOutcome.INFRASTRUCTURE_FAILURE,
        ExecutionOutcome.BACKEND_UNAVAILABLE,
        ExecutionOutcome.POLICY_VIOLATION,
        ExecutionOutcome.RESOURCE_EXHAUSTED,
        ExecutionOutcome.CANCELLED,
    ):
        message = execution.stderr or execution.stdout or outcome.value
        item = _execution_item(
            FailureCategory.INFRASTRUCTURE_ERROR,
            outcome.value,
            message,
            (f"execution outcome was {outcome.value}",),
            (
                "Execution did not produce a trustworthy test result; "
                "infrastructure or policy conditions must be resolved.",
            ),
        )
        items.insert(0, item)
    elif not report_complete:
        lowered_error = error.lower()
        if "not installed" in lowered_error:
            category = FailureCategory.INFRASTRUCTURE_ERROR
            exception_type = "MissingTestDependency"
            inferred = "The execution environment lacks pytest or a required module."
        elif execution.exit_code is not None and (
            execution.exit_code < 0
            or execution.exit_code >= 128
            or execution.exit_code not in (0, 1, 2, 3, 4, 5)
        ):
            category = FailureCategory.PROCESS_CRASH
            exception_type = "ProcessCrash"
            inferred = (
                "The test process ended with an unexpected exit code and no valid "
                "report; a crash or forced termination is possible."
            )
        else:
            category = FailureCategory.INCOMPLETE_REPORT
            exception_type = "IncompleteReport"
            inferred = (
                "No complete structured pytest report was observed; failures may "
                "be missing from this diagnosis."
            )
        items.insert(
            0,
            _execution_item(
                category,
                exception_type,
                error or execution.stderr[-MAX_MESSAGE_CHARS:],
                (
                    f"execution outcome: {outcome.value}",
                    f"exit code: {execution.exit_code}",
                    "structured report complete: False",
                ),
                (inferred,),
            ),
        )
    else:
        if outcome is ExecutionOutcome.FAILED and not items:
            items.append(
                _execution_item(
                    FailureCategory.INCOMPLETE_REPORT,
                    "UnexplainedFailure",
                    "Execution failed without reported failing tests",
                    ("execution outcome was failed with a complete report",),
                    ("The report is complete but contains no failed test record.",),
                )
            )
    if execution.output_truncated:
        observations.append("execution output was truncated by the runtime budget")
        inferences.append(
            "Captured details may be incomplete because output was truncated."
        )
    if not items and outcome is ExecutionOutcome.SUCCESS and report_complete:
        observations.append("no failed or error test records were observed")
    summary["diagnostics"] = len(items)
    summary["groups"] = len({item.group_key for item in items})
    ordered = tuple(sorted(items, key=lambda item: (item.test_id, item.group_key)))
    return DiagnosticReport(
        execution_outcome=outcome.value,
        exit_code=execution.exit_code,
        backend=execution.backend,
        report_complete=report_complete,
        error=_clean(error, 1000),
        summary=dict(summary),
        items=ordered,
        groups=_build_groups(ordered),
        observations=tuple(observations),
        inferences=tuple(inferences),
    )


def ingest_pytest_result(result: PytestResult) -> DiagnosticReport:
    tests = tuple((test.nodeid, test.outcome, test.message) for test in result.tests)
    return build_diagnostic_report(
        result.execution,
        tests,
        report_complete=result.report_complete,
        error=result.error,
    )


def ingest_coverage_result(result: CoverageResult) -> DiagnosticReport:
    tests: list[tuple[str, str, str]] = []
    for record in result.tests:
        nodeid = record.get("nodeid")
        outcome = record.get("outcome")
        message = record.get("message", "")
        if isinstance(nodeid, str) and isinstance(outcome, str):
            tests.append((nodeid, outcome, message if isinstance(message, str) else ""))
    return build_diagnostic_report(
        result.execution,
        tuple(tests),
        report_complete=result.report_complete,
        error=result.error,
    )


def compare_reports(
    previous: DiagnosticReport, current: DiagnosticReport
) -> dict[str, Any]:
    """Compare failure groups across two diagnostic reports."""
    previous_keys = {group.key for group in previous.groups}
    current_keys = {group.key for group in current.groups}
    return {
        "schema_version": 1,
        "new": sorted(current_keys - previous_keys),
        "resolved": sorted(previous_keys - current_keys),
        "persisting": sorted(previous_keys & current_keys),
        "previous_total": len(previous.groups),
        "current_total": len(current.groups),
        "improved": len(previous_keys - current_keys)
        > len(current_keys - previous_keys),
    }


def render_text(report: DiagnosticReport) -> str:
    lines = [
        "CATCH Sentinel diagnostics",
        f"execution: {report.execution_outcome} (exit code {report.exit_code})",
        f"report complete: {report.report_complete}",
        f"tests: passed={report.summary.get('passed', 0)} "
        f"failed={report.summary.get('failed', 0)} "
        f"error={report.summary.get('error', 0)} "
        f"skipped={report.summary.get('skipped', 0)} "
        f"xfail={report.summary.get('xfail', 0)} "
        f"xpass={report.summary.get('xpass', 0)}",
        f"diagnostics: {len(report.items)} in {len(report.groups)} group(s)",
    ]
    if report.error:
        lines.append(f"error: {_clean(report.error, 500)}")
    for item in report.items:
        lines.append(
            f"  [{item.category.value}] {item.test_id} "
            f"({item.exception_type}) at {item.location or 'unknown location'}"
        )
    for group in report.groups:
        sample = ", ".join(group.tests[:3])
        if len(group.tests) > 3:
            sample += ", ..."
        suffix = f" [{sample}]" if sample else ""
        lines.append(
            f"group x{group.count}: [{group.category.value}] {group.key[:120]}{suffix}"
        )
    return "\n".join(lines)


def write_report(path: Path, report: dict[str, Any]) -> None:
    """Write a JSON report atomically; refuse symlink or directory destinations."""
    payload = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=True)
    encoded = payload.encode("utf-8")
    if len(encoded) > MAX_REPORT_BYTES:
        raise ValueError("Diagnostic report exceeds size limit")
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("Unsafe diagnostic report destination")
    if not path.parent.is_dir():
        raise ValueError("Report parent directory does not exist")
    descriptor, temporary = tempfile.mkstemp(prefix=".catch-sentinel-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _bounded_string(value: Any, limit: int, default: str = "") -> str:
    return value[:limit] if isinstance(value, str) else default


def _bounded_string_tuple(value: Any, item_limit: int, count: int) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(item[:item_limit] for item in value[:count] if isinstance(item, str))


def _parse_loaded_item(entry: Any) -> DiagnosticItem:
    if not isinstance(entry, dict):
        raise ValueError("Invalid diagnostic item")
    category_raw = entry.get("category")
    if not isinstance(category_raw, str):
        raise ValueError("Invalid diagnostic item category")
    try:
        category = FailureCategory(category_raw)
    except ValueError as exc:
        raise ValueError("Unknown diagnostic item category") from exc
    for field in ("test_id", "exception_type", "message", "group_key"):
        if not isinstance(entry.get(field), str):
            raise ValueError(f"Invalid diagnostic item {field}")
    location = entry.get("location")
    if location is not None and not isinstance(location, str):
        raise ValueError("Invalid diagnostic item location")
    raw_frames = entry.get("frames", [])
    if not isinstance(raw_frames, list):
        raise ValueError("Invalid diagnostic item frames")
    frames: list[TracebackFrame] = []
    for frame in raw_frames[:MAX_FRAMES]:
        if not isinstance(frame, dict):
            raise ValueError("Invalid diagnostic frame")
        file_name = frame.get("file")
        line = frame.get("line")
        function = frame.get("function")
        if (
            not isinstance(file_name, str)
            or type(line) is not int
            or not isinstance(function, str)
        ):
            raise ValueError("Invalid diagnostic frame fields")
        frames.append(TracebackFrame(file_name[:1000], line, function[:200]))
    for field in ("observed", "inferred"):
        raw_list = entry.get(field, [])
        if not isinstance(raw_list, list) or any(
            not isinstance(item, str) for item in raw_list
        ):
            raise ValueError(f"Invalid diagnostic item {field}")
    return DiagnosticItem(
        test_id=entry["test_id"][:500],
        category=category,
        exception_type=entry["exception_type"][:200],
        message=_clean(entry["message"]),
        location=location[:500] if isinstance(location, str) else None,
        frames=tuple(frames),
        observed=_bounded_string_tuple(entry.get("observed"), 500, 20),
        inferred=_bounded_string_tuple(entry.get("inferred"), 500, 20),
        group_key=entry["group_key"][:1000],
    )


def load_report(path: Path) -> DiagnosticReport:
    if (
        path.is_symlink()
        or not path.is_file()
        or path.stat().st_size > MAX_REPORT_BYTES
    ):
        raise ValueError("Diagnostic report unavailable or unsafe")
    try:
        data: Any = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise ValueError("Diagnostic report is not valid JSON") from exc
    if (
        not isinstance(data, dict)
        or type(data.get("schema_version")) is not int
        or data.get("schema_version") != SENTINEL_SCHEMA_VERSION
        or not isinstance(data.get("groups"), list)
    ):
        raise ValueError("Invalid diagnostic report schema")
    groups: list[DiagnosticGroup] = []
    for entry in data["groups"][:MAX_ITEMS]:
        if not isinstance(entry, dict):
            raise ValueError("Invalid diagnostic group")
        category = entry.get("category")
        if not isinstance(category, str):
            raise ValueError("Invalid diagnostic category")
        try:
            parsed_category = FailureCategory(category)
        except ValueError as exc:
            raise ValueError("Unknown diagnostic category") from exc
        tests = entry.get("tests", [])
        if not isinstance(tests, list) or any(not isinstance(t, str) for t in tests):
            raise ValueError("Invalid diagnostic group tests")
        raw_count = entry.get("count", 0)
        if type(raw_count) is not int or raw_count < 0:
            raise ValueError("Invalid diagnostic group count")
        raw_location = entry.get("location")
        if raw_location is not None and not isinstance(raw_location, str):
            raise ValueError("Invalid diagnostic group location")
        for field in ("key", "exception_type"):
            if not isinstance(entry.get(field, ""), str):
                raise ValueError(f"Invalid diagnostic group {field}")
        for field in ("observed", "inferred"):
            raw_list = entry.get(field, [])
            if not isinstance(raw_list, list) or any(
                not isinstance(item, str) for item in raw_list
            ):
                raise ValueError(f"Invalid diagnostic group {field}")
        groups.append(
            DiagnosticGroup(
                key=_bounded_string(entry.get("key", ""), 500),
                category=parsed_category,
                exception_type=_bounded_string(entry.get("exception_type", ""), 200),
                location=raw_location[:500] if isinstance(raw_location, str) else None,
                count=raw_count,
                tests=tuple(test[:500] for test in tests[:500]),
                observed=_bounded_string_tuple(entry.get("observed"), 500, 20),
                inferred=_bounded_string_tuple(entry.get("inferred"), 500, 20),
            )
        )
    raw_items = data.get("items", [])
    if not isinstance(raw_items, list):
        raise ValueError("Invalid diagnostic items")
    items = tuple(
        sorted(
            (_parse_loaded_item(entry) for entry in raw_items[:MAX_ITEMS]),
            key=lambda item: (item.test_id, item.group_key),
        )
    )
    raw_execution = data.get("execution", {})
    if not isinstance(raw_execution, dict):
        raise ValueError("Invalid diagnostic execution block")
    execution: dict[str, Any] = raw_execution
    raw_summary = data.get("summary")
    summary: dict[str, int] = {}
    if raw_summary is not None:
        if not isinstance(raw_summary, dict):
            raise ValueError("Invalid diagnostic summary")
        for key, value in raw_summary.items():
            if not isinstance(key, str) or type(value) is not int:
                raise ValueError("Invalid diagnostic summary entry")
            summary[key[:100]] = value
    for field in ("observations", "inferences"):
        raw_list = data.get(field, [])
        if not isinstance(raw_list, list) or any(
            not isinstance(item, str) for item in raw_list
        ):
            raise ValueError(f"Invalid diagnostic {field}")
    if not isinstance(execution.get("outcome", ""), str):
        raise ValueError("Invalid diagnostic execution outcome")
    if not isinstance(execution.get("backend", ""), str):
        raise ValueError("Invalid diagnostic execution backend")
    raw_exit = execution.get("exit_code")
    if raw_exit is not None and type(raw_exit) is not int:
        raise ValueError("Invalid diagnostic exit code")
    raw_report_complete = data.get("report_complete")
    if type(raw_report_complete) is not bool:
        raise ValueError("Invalid diagnostic report_complete field")
    raw_error = data.get("error", "")
    if not isinstance(raw_error, str):
        raise ValueError("Invalid diagnostic error field")
    return DiagnosticReport(
        execution_outcome=_bounded_string(execution.get("outcome", ""), 100),
        exit_code=raw_exit,
        backend=_bounded_string(execution.get("backend", ""), 100),
        report_complete=raw_report_complete,
        error=_bounded_string(raw_error, 1000),
        summary=summary,
        items=items,
        groups=tuple(sorted(groups, key=lambda group: group.key)),
        observations=_bounded_string_tuple(data.get("observations"), 1000, 50),
        inferences=_bounded_string_tuple(data.get("inferences"), 1000, 50),
    )
