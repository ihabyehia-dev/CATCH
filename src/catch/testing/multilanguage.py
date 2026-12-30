"""Fail-closed detection and framework execution for CATCH V4.

This is intentionally independent of the Python analysis/coverage/mutation
engines. It never installs packages or executes code during detection.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from catch.runtime.backends.base import ExecutionBackend
from catch.runtime.enums import ExecutionOutcome
from catch.runtime.models import ExecutionBudget, ExecutionRequest, ExecutionResult
from catch.testing.pytest_adapter import PYTEST_OUTCOMES, TestCase

MAX_METADATA_BYTES = 262_144
MAX_REPORT_BYTES = 8_000_000
MAX_TEST_CASES = 100_000
_START = "CATCH_FRAMEWORK_REPORT_START_V1"
_END = "CATCH_FRAMEWORK_REPORT_END_V1"
_SUPPORTED = frozenset(("vitest", "jest", "go"))


@dataclass(frozen=True, slots=True)
class FrameworkDetection:
    framework: str
    language: str
    evidence: str
    runnable: bool

    def to_dict(self) -> dict[str, str | bool]:
        return {
            "framework": self.framework,
            "language": self.language,
            "evidence": self.evidence,
            "runnable": self.runnable,
        }


@dataclass(frozen=True, slots=True)
class FrameworkResult:
    framework: str
    language: str
    execution: ExecutionResult
    tests: tuple[TestCase, ...] = ()
    report_complete: bool = False
    error: str = ""

    @property
    def counts(self) -> dict[str, int]:
        result = dict.fromkeys(PYTEST_OUTCOMES, 0)
        for case in self.tests:
            result[case.outcome] += 1
        return result

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "framework": self.framework,
            "language": self.language,
            "execution": self.execution.to_dict(),
            "tests": [case.to_dict() for case in self.tests],
            "counts": self.counts,
            "report_complete": self.report_complete,
            "error": self.error,
        }


def _safe_metadata(root: Path, relative: str) -> str | None:
    path = root / relative
    if path.is_symlink() or not path.is_file():
        return None
    if path.stat().st_size > MAX_METADATA_BYTES:
        return None
    return path.read_text(encoding="utf-8", errors="replace")


def detect_frameworks(root: Path) -> tuple[FrameworkDetection, ...]:
    """Inspect only metadata, never run code or recursively enumerate packages."""
    if not root.is_dir():
        raise ValueError("Project directory does not exist")
    found: dict[str, FrameworkDetection] = {}
    package = _safe_metadata(root, "package.json")
    if package is not None:
        try:
            data = json.loads(package)
        except (ValueError, TypeError):
            data = {}
        if isinstance(data, dict):
            deps = {}
            for key in ("dependencies", "devDependencies", "optionalDependencies"):
                source = data.get(key)
                if isinstance(source, dict):
                    deps.update(source)
            for framework in ("vitest", "jest"):
                if framework in deps and isinstance(deps[framework], str):
                    found[framework] = FrameworkDetection(
                        framework,
                        "javascript/typescript",
                        f"package.json:{framework}",
                        True,
                    )
            scripts = data.get("scripts")
            test_script = scripts.get("test") if isinstance(scripts, dict) else None
            if isinstance(test_script, str) and len(test_script) <= 2048:
                for framework in ("vitest", "jest"):
                    if re.search(
                        r"(?:^|[\s/&])" + framework + r"(?:$|[\s;/-])", test_script
                    ):
                        found.setdefault(
                            framework,
                            FrameworkDetection(
                                framework,
                                "javascript/typescript",
                                "package.json:scripts.test",
                                True,
                            ),
                        )
            if isinstance(data.get("jest"), dict):
                found.setdefault(
                    "jest",
                    FrameworkDetection(
                        "jest", "javascript/typescript", "package.json:jest", True
                    ),
                )
    for framework, names in (
        (
            "vitest",
            (
                "vitest.config.ts",
                "vitest.config.js",
                "vitest.config.mts",
                "vitest.config.mjs",
                "vitest.workspace.ts",
            ),
        ),
        (
            "jest",
            (
                "jest.config.js",
                "jest.config.ts",
                "jest.config.cjs",
                "jest.config.mjs",
                "jest.config.json",
            ),
        ),
    ):
        for name in names:
            if (root / name).is_file() and not (root / name).is_symlink():
                found.setdefault(
                    framework,
                    FrameworkDetection(framework, "javascript/typescript", name, True),
                )
                break
    if _safe_metadata(root, "go.mod") is not None:
        found["go"] = FrameworkDetection("go", "go", "go.mod", True)
    if _safe_metadata(root, "pom.xml") is not None:
        found["maven"] = FrameworkDetection("maven", "java", "pom.xml", False)
    if _safe_metadata(root, "Cargo.toml") is not None:
        found["cargo"] = FrameworkDetection("cargo", "rust", "Cargo.toml", False)
    if any(_safe_metadata(root, p) is not None for p in ("pytest.ini", "conftest.py")):
        found["pytest"] = FrameworkDetection(
            "pytest", "python", "pytest.ini/conftest.py", True
        )
    elif (pyproject := _safe_metadata(root, "pyproject.toml")) is not None and (
        "pytest" in pyproject or "[tool.pytest" in pyproject
    ):
        found["pytest"] = FrameworkDetection("pytest", "python", "pyproject.toml", True)
    return tuple(found[k] for k in sorted(found))


def _fail(
    framework: str, language: str, execution: ExecutionResult, error: str
) -> FrameworkResult:
    return FrameworkResult(framework, language, execution, error=error)


def _safe_case(nodeid: str, outcome: str, duration: float, message: str) -> TestCase:
    if not nodeid or len(nodeid) > 2048 or outcome not in PYTEST_OUTCOMES:
        raise ValueError("Invalid test identifier or outcome")
    if not math.isfinite(duration) or duration < 0:
        raise ValueError("Invalid test duration")
    return TestCase(nodeid, outcome, duration, message[:4096])


def _parse_js_json(raw: object) -> tuple[TestCase, ...]:
    if not isinstance(raw, dict) or not isinstance(raw.get("testResults"), list):
        raise ValueError("Missing JavaScript test results")
    suites = raw["testResults"]
    if len(suites) > MAX_TEST_CASES:
        raise ValueError("Too many suites")
    tests: list[TestCase] = []
    statuses = {
        "passed": "passed",
        "failed": "failed",
        "pending": "skipped",
        "skipped": "skipped",
        "disabled": "skipped",
        "todo": "skipped",
    }
    for suite in suites:
        if not isinstance(suite, dict) or not isinstance(
            suite.get("assertionResults"), list
        ):
            raise ValueError("Malformed JavaScript test suite")
        filename = str(suite.get("name") or "unknown").replace("\\", "/")
        if filename.startswith("/workspace/"):
            filename = filename[len("/workspace/") :]
        elif "/workspace/" in filename:
            filename = filename.split("/workspace/", 1)[1]
        elif re.match(r"^[A-Za-z]:/", filename):
            filename = Path(filename).name
        for assertion in suite["assertionResults"]:
            if not isinstance(assertion, dict):
                raise ValueError("Malformed assertion")
            original = assertion.get("status")
            if not isinstance(original, str) or original not in statuses:
                raise ValueError("Unknown test status")
            title = assertion.get("fullName") or assertion.get("title")
            if not isinstance(title, str) or not title:
                raise ValueError("Missing assertion name")
            duration_ms = assertion.get("duration")
            seconds = (
                float(duration_ms) / 1000
                if isinstance(duration_ms, (int, float))
                else 0.0
            )
            messages = assertion.get("failureMessages") or []
            if not isinstance(messages, list):
                raise ValueError("Malformed failure messages")
            message = "\n".join(item for item in messages[:3] if isinstance(item, str))
            tests.append(
                _safe_case(f"{filename}::{title}", statuses[original], seconds, message)
            )
            if len(tests) > MAX_TEST_CASES:
                raise ValueError("Too many test cases")
    total = raw.get("numTotalTests")
    if type(total) is int and total != len(tests):
        raise ValueError("JavaScript test count does not match report")
    if not tests:
        raise ValueError("No tests executed")
    return tuple(tests)


def _decode_js(stdout: str) -> tuple[tuple[TestCase, ...], int] | None:
    normalized = stdout.replace("\r\n", "\n").replace("\r", "\n")
    end = normalized.rfind("\n" + _END)
    if end < 0:
        return None
    start = normalized.rfind("\n" + _START + "\n", 0, end)
    if start < 0:
        return None
    payload = normalized[start + len(_START) + 2 : end]
    if len(payload.encode("utf-8")) > MAX_REPORT_BYTES:
        return None
    try:
        parsed = json.loads(payload)
        if not isinstance(parsed, dict) or parsed.get("schema_version") != 1:
            return None
        code = parsed.get("exit_code")
        if type(code) is not int or not isinstance(parsed.get("report"), dict):
            return None
        return _parse_js_json(parsed["report"]), code
    except (ValueError, TypeError, KeyError, OverflowError):
        return None


def _parse_go_json(stdout: str) -> tuple[TestCase, ...]:
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    package_failure: set[str] = set()
    packages_passed: set[str] = set()
    for line in stdout.splitlines():
        if not line.strip():
            continue
        if len(line) > 262_144:
            raise ValueError("Oversized Go event")
        event = json.loads(line)
        if not isinstance(event, dict) or event.get("Action") not in (
            "start",
            "run",
            "pause",
            "cont",
            "pass",
            "fail",
            "skip",
            "output",
            "bench",
        ):
            raise ValueError("Unexpected Go test event")
        package = event.get("Package")
        if not isinstance(package, str) or len(package) > 512:
            raise ValueError("Missing Go package")
        action = event["Action"]
        name = event.get("Test")
        if name is None:
            if action == "fail":
                package_failure.add(package)
            elif action == "pass":
                packages_passed.add(package)
            continue
        if not isinstance(name, str) or not name or len(name) > 1500:
            raise ValueError("Invalid Go test name")
        key = (package, name)
        record = latest.setdefault(
            key, {"outcome": None, "duration": 0.0, "messages": []}
        )
        if action in ("pass", "fail", "skip"):
            record["outcome"] = {"pass": "passed", "fail": "failed", "skip": "skipped"}[
                action
            ]
            elapsed = event.get("Elapsed", 0)
            record["duration"] = (
                float(elapsed) if type(elapsed) in (float, int) else 0.0
            )
        if action == "output" and len(record["messages"]) < 8:
            message = event.get("Output")
            if isinstance(message, str):
                record["messages"].append(message[:400])
        if len(latest) > MAX_TEST_CASES:
            raise ValueError("Too many Go test cases")
    if not latest:
        raise ValueError("No Go test cases executed")
    if any(item["outcome"] is None for item in latest.values()):
        raise ValueError("Go test events incomplete")
    tests = [
        _safe_case(
            f"{package}::{name}",
            data["outcome"],
            data["duration"],
            "".join(data["messages"]),
        )
        for (package, name), data in latest.items()
    ]
    for package in sorted(package_failure):
        if not any(
            key[0] == package and data["outcome"] == "failed"
            for key, data in latest.items()
        ):
            tests.append(
                _safe_case(
                    f"package:{package}",
                    "error",
                    0.0,
                    "Go package failed outside a reported test",
                )
            )
    return tuple(tests)


def run_framework(
    backend: ExecutionBackend,
    root: Path,
    framework: str,
    *,
    budget: ExecutionBudget | None = None,
    trusted_local: bool = False,
) -> FrameworkResult:
    """Run supported tools through a trusted backend, never via a host shell."""
    if framework not in _SUPPORTED:
        raise ValueError("Unsupported framework")
    detected = {item.framework: item for item in detect_frameworks(root)}
    if framework not in detected:
        raise ValueError("Selected framework was not detected in project metadata")
    language = detected[framework].language
    budget = budget or ExecutionBudget(
        timeout_seconds=120.0, max_output_bytes=8_388_608
    )
    if framework in ("vitest", "jest"):
        driver = Path(__file__).with_name("js_driver.js").read_text(encoding="utf-8")
        argv = ("node", "-e", driver, framework)
    else:
        argv = ("go", "test", "-json", "./...")
    execution = backend.execute(
        ExecutionRequest(
            root=root, argv=argv, budget=budget, trusted_local=trusted_local
        )
    )
    if execution.output_truncated:
        return _fail(
            framework,
            language,
            execution,
            "Execution output truncated; report incomplete",
        )
    if execution.outcome not in (ExecutionOutcome.SUCCESS, ExecutionOutcome.FAILED):
        return _fail(
            framework, language, execution, "Execution did not complete normally"
        )
    if framework in ("vitest", "jest"):
        decoded = _decode_js(execution.stdout)
        if decoded is None:
            if "CATCH_FRAMEWORK_TOOLCHAIN_MISSING" in execution.stderr:
                return _fail(
                    framework,
                    language,
                    execution,
                    f"{framework} is not installed in the approved execution environment",
                )
            if "CATCH_FRAMEWORK_LAUNCH_FAILED" in execution.stderr:
                return _fail(
                    framework,
                    language,
                    execution,
                    f"{framework} could not launch within the execution limits",
                )
            return _fail(
                framework,
                language,
                execution,
                "No valid structured JavaScript test report received; check framework availability and configuration",
            )
        tests, code = decoded
        if execution.exit_code != code:
            return _fail(
                framework,
                language,
                execution,
                "Runner exit code does not match structured report",
            )
    else:
        try:
            tests = _parse_go_json(execution.stdout)
        except (ValueError, TypeError, OverflowError):
            return _fail(
                framework,
                language,
                execution,
                "No complete structured Go test report received",
            )
    has_failures = any(item.outcome in ("failed", "error") for item in tests)
    if (execution.exit_code == 0 and has_failures) or (
        execution.exit_code != 0 and not has_failures
    ):
        return _fail(
            framework,
            language,
            execution,
            "Test results do not agree with execution status",
        )
    return FrameworkResult(framework, language, execution, tests, True)
