"""CATCH Scope: bounded, structured baseline Python line coverage."""

from __future__ import annotations

import base64
import json
import os
import stat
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

spec = json.loads(sys.argv[1])
mode = spec["mode"]
coverage_roots = list(spec["coverage_roots"])
allow_top = set(spec.get("allow_top_files", ()))
explicit_source = spec.get("explicit_source")
args = sys.argv[2:]


def _test_like(relative):
    parts = relative.split("/")
    name = parts[-1]
    if any(part.lower() in ("tests", "test") for part in parts[:-1]):
        return True
    return (
        name == "conftest.py"
        or name == "test.py"
        or name.startswith("test_")
        or name.endswith("_test.py")
    )


def _included(relative):
    if mode == "explicit":
        if explicit_source is not None and os.path.isfile(explicit_source):
            expected = os.path.normpath(explicit_source).replace("\\", "/")
            return relative == expected
        return True
    if relative in allow_top:
        return True
    if _test_like(relative):
        return False
    for root in coverage_roots:
        root = root.rstrip("/")
        if root and root != "." and (
            relative == root or relative.startswith(root + "/")
        ):
            return True
    return False


if mode == "explicit":
    source = explicit_source
    cov_source = [
        source if os.path.isdir(source) else os.path.dirname(source) or "."
    ]
else:
    cov_source = [root for root in coverage_roots if root]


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
            self.results[key] = {"nodeid": key, "outcome": "error",
                "duration_seconds": 0.0, "message": str(report.longrepr)[:4096]}

collector = Collector()
try:
    cov = coverage.Coverage(data_file=None, source=cov_source, config_file=False)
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
            if relative == ".." or relative.startswith("../"):
                continue
            if not _included(relative):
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
        if mode != "explicit" and not _included(relative):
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
    sources: tuple[str, ...] = ()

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
            "sources": list(self.sources),
            "files": [f.to_dict() for f in self.files],
            "tests": list(self.tests),
            "test_files": {k: list(v) for k, v in self.test_files},
        }


_NO_PRODUCTION_SOURCE = ".catch-no-production-source"
_AUTO_IGNORED_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".tox",
        ".nox",
        ".venv",
        ".direnv",
        "venv",
        "env",
        "node_modules",
        "__pycache__",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        "build",
        "dist",
        ".idea",
        ".vscode",
        "site-packages",
        "tests",
        "test",
        "testing",
        "__tests__",
        "docs",
        "doc",
        "examples",
        "example",
        "samples",
        "sample",
        "scripts",
        "tools",
        "benchmarks",
        "benchmark",
        "htmlcov",
        "vendor",
        "third_party",
        "third-party",
    }
)
_AUTO_IGNORED_FILES = frozenset({"conftest.py", "noxfile.py", "setup.py"})


_AUTO_SCAN_ENTRY_LIMIT = 10_000


@dataclass(frozen=True, slots=True)
class _SourcePlan:
    mode: str
    sources: tuple[str, ...]
    coverage_roots: tuple[str, ...]
    allow_top_files: tuple[str, ...] = ()
    explicit_source: str | None = None
    discovery_error: str = ""


def validate_coverage_source(source: str) -> None:
    if (
        not source
        or source.startswith(("/", "\\"))
        or ":" in source
        or "\x00" in source
        or any(part == ".." for part in source.replace("\\", "/").split("/"))
    ):
        raise ValueError("Coverage source must be within the workspace")


def _is_reparse_stat(info: os.stat_result) -> bool:
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & reparse_flag
    )


def _is_test_file_name(name: str) -> bool:
    return (
        name == "conftest.py"
        or name == "test.py"
        or name.startswith("test_")
        or name.endswith("_test.py")
    )


def _contains_production_python(
    directory: Path, *, limit: int | None = None
) -> tuple[bool, bool]:
    """Return (found, complete) for bounded production-source discovery.

    ``complete`` is False when a bounded scan or filesystem error prevented a
    conclusive answer.  Reporting such a scan as an empty production source
    list would falsely claim complete coverage of the workspace.
    """
    if limit is None:
        limit = _AUTO_SCAN_ENTRY_LIMIT
    stack = [directory]
    seen = 0
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as entries:
                items = sorted(entries, key=lambda entry: entry.name)
        except OSError:
            return False, False
        for entry in items:
            seen += 1
            if seen > limit:
                return False, False
            name = entry.name
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError:
                return False, False
            if _is_reparse_stat(info):
                continue
            lower = name.lower()
            if stat.S_ISDIR(info.st_mode):
                if (
                    name.startswith(".")
                    or lower in _AUTO_IGNORED_DIRS
                    or lower.endswith(".egg-info")
                ):
                    continue
                stack.append(Path(entry.path))
            elif (
                stat.S_ISREG(info.st_mode)
                and name.endswith(".py")
                and not _is_test_file_name(name)
            ):
                return True, True
    return False, True


def _has_package_marker(directory: Path) -> tuple[bool, bool]:
    """Return (is_package_like, complete) for deterministic layout detection."""
    try:
        info = os.lstat(directory / "__init__.py")
    except FileNotFoundError:
        pass
    except OSError:
        return False, False
    else:
        if stat.S_ISREG(info.st_mode) and not _is_reparse_stat(info):
            return True, True
    try:
        with os.scandir(directory) as entries:
            items = sorted(entries, key=lambda entry: entry.name)
    except OSError:
        return False, False
    for entry in items:
        try:
            info = entry.stat(follow_symlinks=False)
        except OSError:
            return False, False
        if not (
            stat.S_ISDIR(info.st_mode)
            and not _is_reparse_stat(info)
            and entry.name.isidentifier()
        ):
            continue
        try:
            marker = os.lstat(Path(entry.path) / "__init__.py")
        except FileNotFoundError:
            continue
        except OSError:
            return False, False
        if stat.S_ISREG(marker.st_mode) and not _is_reparse_stat(marker):
            return True, True
    return False, True


def _empty_source_plan() -> _SourcePlan:
    return _SourcePlan("default", (), (_NO_PRODUCTION_SOURCE,), (), None)


def _incomplete_source_plan(message: str) -> _SourcePlan:
    return _SourcePlan("default", (), (), (), None, message)


def _resolve_source_plan(root: Path, source: str | None) -> _SourcePlan:
    if source is not None:
        validate_coverage_source(source)
        return _SourcePlan("explicit", (source,), (), (), source)

    root_path = Path(root)
    try:
        root_info = os.stat(root_path)
    except OSError:
        return _incomplete_source_plan(
            "Production source discovery failed: workspace root is unavailable"
        )
    if not stat.S_ISDIR(root_info.st_mode):
        return _incomplete_source_plan(
            "Production source discovery failed: workspace root is not a directory"
        )
    try:
        with os.scandir(root_path) as entries:
            top = sorted(entries, key=lambda entry: entry.name)
    except OSError:
        return _incomplete_source_plan(
            "Production source discovery failed: workspace root is unreadable"
        )

    directories: list[tuple[str, Path]] = []
    top_files: list[str] = []
    for entry in top:
        name = entry.name
        if name.startswith("."):
            continue
        try:
            info = entry.stat(follow_symlinks=False)
        except OSError:
            return _incomplete_source_plan(
                "Production source discovery failed: workspace entry is unreadable"
            )
        if _is_reparse_stat(info):
            continue
        if stat.S_ISDIR(info.st_mode):
            lower = name.lower()
            if lower in _AUTO_IGNORED_DIRS or lower.endswith(".egg-info"):
                continue
            directories.append((name, Path(entry.path)))
        elif (
            stat.S_ISREG(info.st_mode)
            and name.endswith(".py")
            and not _is_test_file_name(name)
            and name.lower() not in _AUTO_IGNORED_FILES
        ):
            top_files.append(name)

    for name, path in directories:
        if name == "src":
            found, complete = _contains_production_python(path)
            if not complete:
                return _incomplete_source_plan(
                    "Production source discovery incomplete: bounded scan "
                    "could not inspect every candidate directory under src"
                )
            if found:
                allow_top = tuple(top_files)
                roots = ["src"] + (["."] if allow_top else [])
                return _SourcePlan(
                    "default",
                    ("src", *allow_top),
                    tuple(roots),
                    allow_top,
                    None,
                )

    package_dirs: list[str] = []
    other_dirs: list[str] = []
    for name, path in directories:
        found, complete = _contains_production_python(path)
        if not complete:
            return _incomplete_source_plan(
                "Production source discovery incomplete: bounded scan "
                f"could not inspect every candidate directory under {name}"
            )
        if not found:
            continue
        is_package, marker_complete = _has_package_marker(path)
        if not marker_complete:
            return _incomplete_source_plan(
                "Production source discovery incomplete: package layout "
                f"could not be determined for {name}"
            )
        if is_package:
            package_dirs.append(name)
        else:
            other_dirs.append(name)

    selected_dirs = tuple(package_dirs if package_dirs else other_dirs)
    allow_top = tuple(top_files)
    roots = list(selected_dirs)
    if allow_top:
        roots.append(".")
    sources = selected_dirs + allow_top
    if not roots:
        return _empty_source_plan()
    return _SourcePlan("default", sources, tuple(roots), allow_top, None)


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
                or test.get("outcome")
                not in ("passed", "failed", "skipped", "error", "xfail", "xpass")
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
    source: str | None = None,
    args: tuple[str, ...] = (),
    budget: ExecutionBudget | None = None,
    trusted_local: bool = False,
    python_executable: str = "python",
) -> CoverageResult:
    """Collect baseline line coverage; only trusted_local=True permits local execution.

    With ``source=None`` the default production source roots are detected from
    the workspace layout (``src`` or flat package/module layouts) and test files
    are excluded. An explicit source is always honored unchanged.
    """
    plan = _resolve_source_plan(Path(root), source)
    if any("\x00" in arg for arg in args):
        raise ValueError("Invalid pytest argument")
    if plan.discovery_error:
        # Fail closed without executing tests against an incomplete source plan.
        execution = ExecutionResult(
            outcome=ExecutionOutcome.INFRASTRUCTURE_FAILURE,
            stderr=plan.discovery_error,
            backend=backend.name,
        )
        return CoverageResult(execution, error=plan.discovery_error)
    encoded = base64.b64encode(_CHILD.encode("utf-8")).decode("ascii")
    bootstrap = "import base64;exec(base64.b64decode('" + encoded + "'))"
    spec = json.dumps(
        {
            "mode": plan.mode,
            "coverage_roots": list(plan.coverage_roots),
            "allow_top_files": list(plan.allow_top_files),
            "explicit_source": plan.explicit_source,
        },
        ensure_ascii=True,
        separators=(",", ":"),
    )
    request = ExecutionRequest(
        root=root,
        argv=(python_executable, "-c", bootstrap, spec, *args),
        budget=budget or ExecutionBudget(max_output_bytes=8_388_608),
        trusted_local=trusted_local,
    )
    execution = backend.execute(request)
    if execution.output_truncated:
        return CoverageResult(
            execution,
            error="Execution output truncated; coverage incomplete",
            sources=plan.sources,
        )
    decoded = _decode(execution.stdout)
    if decoded is None:
        if "CATCH_SCOPE_MISSING_COVERAGE" in execution.stderr:
            error = "coverage.py is not installed in the execution environment"
        elif "CATCH_SCOPE_MISSING_PYTEST" in execution.stderr:
            error = "pytest is not installed in the execution environment"
        else:
            error = "No valid structured coverage report received"
        return CoverageResult(execution, error=error, sources=plan.sources)
    files, tests, code, test_files = decoded
    if execution.exit_code != code:
        return CoverageResult(
            execution,
            error="Coverage report exit code mismatch",
            sources=plan.sources,
        )
    if execution.outcome not in (ExecutionOutcome.SUCCESS, ExecutionOutcome.FAILED):
        return CoverageResult(
            execution,
            error="Execution did not complete normally",
            sources=plan.sources,
        )
    return CoverageResult(
        execution,
        files,
        tests,
        True,
        test_files=test_files,
        sources=plan.sources,
    )
