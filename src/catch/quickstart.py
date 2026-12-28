"""Beginner-friendly CATCH project health check built on the existing engines.

``catch PATH`` and ``catch PATH --deep`` orchestrate Lens, Verify, Scope,
Sentinel, Runtime and (only in deep mode) Mutator.  This module contains no
static-analysis rules, test runner, coverage collector, mutation operator or
verification gate implementation of its own.
"""

from __future__ import annotations

import json
import math
import sys
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

from catch.config import CatchConfig, load_config
from catch.lens import RepositoryAnalysis, analyze_repository
from catch.lens.discovery import validate_root
from catch.lens.models import SourceKind
from catch.runtime.backends.base import ExecutionBackend
from catch.runtime.enums import ExecutionOutcome
from catch.runtime.models import ExecutionBudget, ExecutionRequest
from catch.verify import (
    OverallStatus,
    StageResult,
    StageStatus,
    VerificationReport,
    VerifyOptions,
    run_verification,
)

QUICKSTART_SCHEMA_VERSION = 1

DEFAULT_TIMEOUT_SECONDS = 300.0
DEFAULT_MUTATION_MAX_MUTANTS = 10
DEFAULT_MUTATION_MAX_PER_FILE = 5
DEFAULT_MUTATION_MAX_FILES = 10
DEFAULT_MUTATION_TIMEOUT_SECONDS = 60.0

QUICKSTART_EXIT_OK = 0
QUICKSTART_EXIT_CHECKS = 4
QUICKSTART_EXIT_INFRASTRUCTURE = 5

_PROBE_TIMEOUT_SECONDS = 30.0
_PROBE_OUTPUT_LIMIT = 65_536
_PROBE_MARKER = "CATCH_QUICKSTART_PROBE_V1:"
# -I isolates interpreter startup from the target repository working directory
# and from PYTHONPATH, so probing cannot import project code by shadowing.
_PROBE_SCRIPT = (
    "import importlib.util, json\n"
    "def _has(name):\n"
    "    try:\n"
    "        return importlib.util.find_spec(name) is not None\n"
    "    except Exception:\n"
    "        return False\n"
    "print('CATCH_QUICKSTART_PROBE_V1:' + json.dumps("
    "{'pytest': _has('pytest'), 'coverage': _has('coverage')}))\n"
)

_UNRESOLVED_MUTANT_STATUSES = (
    "invalid",
    "timed-out",
    "execution-error",
    "unsupported",
    "inconclusive",
)


class QuickstartMode(StrEnum):
    STANDARD = "standard"
    DEEP = "deep"


def _validate_timeout(value: object, name: str) -> None:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value <= 0
    ):
        raise ValueError(f"{name} must be positive and finite")


@dataclass(frozen=True, slots=True)
class QuickstartOptions:
    """Options for the guided health check; defaults are beginner-safe.

    ``mutation_timeout_seconds`` is an optional override for mutation
    execution. Leaving it as ``None`` keeps the independent 60-second
    mutation default, while an explicit value applies to the baseline and
    every mutant run (the CLI sets it whenever ``--timeout`` is supplied).
    """

    deep: bool = False
    trusted_local: bool = False
    python_executable: str | None = None
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    pytest_args: tuple[str, ...] = ()
    mutation_timeout_seconds: float | None = None

    @property
    def effective_mutation_timeout_seconds(self) -> float:
        if self.mutation_timeout_seconds is None:
            return DEFAULT_MUTATION_TIMEOUT_SECONDS
        return float(self.mutation_timeout_seconds)

    def __post_init__(self) -> None:
        if not isinstance(self.deep, bool):
            raise ValueError("deep must be a boolean")
        if not isinstance(self.trusted_local, bool):
            raise ValueError("trusted_local must be a boolean")
        _validate_timeout(self.timeout_seconds, "timeout")
        if self.mutation_timeout_seconds is not None:
            _validate_timeout(self.mutation_timeout_seconds, "mutation timeout")
        if self.python_executable is not None and (
            not isinstance(self.python_executable, str)
            or not self.python_executable
            or "\x00" in self.python_executable
        ):
            raise ValueError("python executable must be a nonempty path")
        if any(not isinstance(arg, str) or "\x00" in arg for arg in self.pytest_args):
            raise ValueError("Invalid pytest argument")


@dataclass(frozen=True, slots=True)
class EnvironmentProbe:
    """Result of checking pytest/coverage availability through the backend."""

    attempted: bool = False
    executed: bool = False
    pytest_available: bool | None = None
    coverage_available: bool | None = None
    error: str = ""


@dataclass(frozen=True, slots=True)
class AnalysisSummary:
    status: str = "unavailable"
    summary: str = ""
    error: str = ""
    files_total: int = 0
    files_source: int = 0
    files_test: int = 0
    lines_total: int = 0
    functions_total: int = 0
    classes_total: int = 0
    imports_total: int = 0
    diagnostics_total: int = 0
    skipped_paths_total: int = 0
    diagnostics: tuple[dict[str, Any], ...] = ()
    skipped_paths: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "summary": self.summary,
            "error": self.error,
            "files_total": self.files_total,
            "files_source": self.files_source,
            "files_test": self.files_test,
            "lines_total": self.lines_total,
            "functions_total": self.functions_total,
            "classes_total": self.classes_total,
            "imports_total": self.imports_total,
            "diagnostics_total": self.diagnostics_total,
            "skipped_paths_total": self.skipped_paths_total,
            "diagnostics": [dict(item) for item in self.diagnostics],
            "skipped_paths": list(self.skipped_paths),
        }


@dataclass(frozen=True, slots=True)
class TestsSummary:
    status: str = "skipped"
    summary: str = ""
    error: str = ""
    passed: int = 0
    failed: int = 0
    skipped: int = 0
    xfail: int = 0
    xpass: int = 0
    errors: int = 0
    collection_errors: int = 0
    report_complete: bool = False
    coverage_collected: bool = False
    test_files: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "summary": self.summary,
            "error": self.error,
            "passed": self.passed,
            "failed": self.failed,
            "skipped": self.skipped,
            "xfail": self.xfail,
            "xpass": self.xpass,
            "errors": self.errors,
            "collection_errors": self.collection_errors,
            "report_complete": self.report_complete,
            "coverage_collected": self.coverage_collected,
            "test_files": list(self.test_files),
        }


@dataclass(frozen=True, slots=True)
class CoverageSummary:
    status: str = "not-measured"
    kind: str = "line"
    percent: float | None = None
    reason: str = ""
    files_measured: int = 0
    sources: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "kind": self.kind,
            "percent": self.percent,
            "reason": self.reason,
            "files_measured": self.files_measured,
            "sources": list(self.sources),
        }


@dataclass(frozen=True, slots=True)
class MutationSummary:
    enabled: bool = False
    status: str = "skipped"
    score: float | None = None
    evaluated: int = 0
    unresolved: int = 0
    counts: dict[str, int] = field(default_factory=dict)
    budget: dict[str, Any] = field(default_factory=dict)
    reason: str = ""
    error: str = ""
    report: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "status": self.status,
            "score": self.score,
            "evaluated": self.evaluated,
            "unresolved": self.unresolved,
            "counts": dict(sorted(self.counts.items())),
            "budget": dict(self.budget),
            "reason": self.reason,
            "error": self.error,
            "report": self.report,
        }


@dataclass(frozen=True, slots=True)
class QuickstartReport:
    project: str
    mode: str
    backend: str
    python_executable: str
    verification: VerificationReport
    analysis: AnalysisSummary
    tests: TestsSummary
    coverage: CoverageSummary
    mutation: MutationSummary
    next_steps: tuple[str, ...] = ()
    root: str = "."

    @property
    def status(self) -> str:
        if (
            self.verification.overall is OverallStatus.PASSED
            and self.coverage.status != "measured"
        ):
            # Coverage is part of the health check: a run that could not
            # measure it must not be presented as an overall success.
            return OverallStatus.INCONCLUSIVE.value
        return self.verification.overall.value

    @property
    def exit_code(self) -> int:
        if self.verification.overall is OverallStatus.PASSED:
            if self.coverage.status == "measured":
                return QUICKSTART_EXIT_OK
            return QUICKSTART_EXIT_CHECKS
        if self.verification.overall is OverallStatus.INFRASTRUCTURE_ERROR:
            return QUICKSTART_EXIT_INFRASTRUCTURE
        return QUICKSTART_EXIT_CHECKS

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": QUICKSTART_SCHEMA_VERSION,
            "project": self.project,
            "root": self.root,
            "mode": self.mode,
            "backend": self.backend,
            "python_executable": self.python_executable,
            "status": self.status,
            "exit_code": self.exit_code,
            "analysis": self.analysis.to_dict(),
            "tests": self.tests.to_dict(),
            "coverage": self.coverage.to_dict(),
            "verification": self.verification.to_dict(),
            "mutation": self.mutation.to_dict(),
            "next_steps": list(self.next_steps),
        }


def _decode_probe(stdout: str) -> tuple[bool, bool] | None:
    if len(stdout) > 262_144:
        return None
    normalized = stdout.replace("\r\n", "\n").replace("\r", "\n")
    for line in reversed(normalized.splitlines()):
        if not line.startswith(_PROBE_MARKER):
            continue
        raw = line[len(_PROBE_MARKER) :]
        if len(raw) > 1024:
            continue
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            continue
        if not isinstance(data, dict):
            continue
        pytest_ok = data.get("pytest")
        coverage_ok = data.get("coverage")
        if type(pytest_ok) is bool and type(coverage_ok) is bool:
            return pytest_ok, coverage_ok
    return None


def _single_line(value: str, limit: int = 300) -> str:
    return " ".join(value.split())[:limit]


def probe_environment(
    backend: ExecutionBackend,
    root: Path,
    *,
    python_executable: str,
    trusted_local: bool = False,
    timeout_seconds: float = _PROBE_TIMEOUT_SECONDS,
) -> EnvironmentProbe:
    """Check pytest/coverage import availability through the approved backend."""
    budget = ExecutionBudget(
        timeout_seconds=min(timeout_seconds, _PROBE_TIMEOUT_SECONDS),
        max_output_bytes=_PROBE_OUTPUT_LIMIT,
    )
    request = ExecutionRequest(
        root=root,
        argv=(python_executable, "-I", "-c", _PROBE_SCRIPT),
        budget=budget,
        trusted_local=trusted_local,
    )
    try:
        result = backend.execute(request)
    except (OSError, ValueError, RuntimeError) as exc:
        return EnvironmentProbe(
            attempted=True,
            error=_single_line(f"{type(exc).__name__}: {exc}"),
        )
    if result.output_truncated:
        return EnvironmentProbe(
            attempted=True, error="environment probe output was truncated"
        )
    decoded = _decode_probe(result.stdout)
    if (
        result.outcome is not ExecutionOutcome.SUCCESS
        or result.exit_code != 0
        or decoded is None
    ):
        detail = _single_line(result.stderr)
        if not detail:
            if result.exit_code is not None:
                detail = f"environment probe exited with code {result.exit_code}"
            else:
                detail = f"environment probe outcome: {result.outcome.value}"
        return EnvironmentProbe(attempted=True, error=detail)
    pytest_ok, coverage_ok = decoded
    return EnvironmentProbe(
        attempted=True,
        executed=True,
        pytest_available=pytest_ok,
        coverage_available=coverage_ok,
    )


def _resolve_python(backend: ExecutionBackend, options: QuickstartOptions) -> str:
    if options.python_executable is not None:
        return options.python_executable
    if backend.name == "local":
        return sys.executable
    return "python"


def _try_analysis(resolved: Path, config: CatchConfig) -> RepositoryAnalysis | None:
    try:
        return analyze_repository(resolved, options=config.discovery_options())
    except (OSError, ValueError, RuntimeError):
        # Verify performs the same analysis and records a structured stage
        # infrastructure error. Falling back to its own run keeps that contract.
        return None


def _has_test_files(analysis: RepositoryAnalysis) -> bool:
    return any(item.kind is SourceKind.TEST for item in analysis.files)


def _mutation_files(analysis: RepositoryAnalysis | None) -> tuple[str, ...] | None:
    if analysis is None:
        return None
    return tuple(item.path for item in analysis.files if item.kind is SourceKind.SOURCE)


def run_quickstart(
    backend: ExecutionBackend,
    root: Path | str,
    *,
    options: QuickstartOptions | None = None,
) -> QuickstartReport:
    """Run the standard or deep health check using existing CATCH engines."""
    opts = options or QuickstartOptions()
    resolved = validate_root(root)
    config = load_config(resolved)
    if backend.name == "local" and not opts.trusted_local:
        raise ValueError(
            "Local execution requires explicit --trust-local authorization"
        )
    python_executable = _resolve_python(backend, opts)

    analysis = _try_analysis(resolved, config)

    probe = EnvironmentProbe()
    if (
        analysis is not None
        and not analysis.has_diagnostics
        and _has_test_files(analysis)
    ):
        probe = probe_environment(
            backend,
            resolved,
            python_executable=python_executable,
            trusted_local=opts.trusted_local,
        )
    enable_coverage = (
        probe.executed
        and probe.pytest_available is True
        and probe.coverage_available is True
    )

    discovery_options = config.discovery_options()
    mutation_timeout_seconds = opts.effective_mutation_timeout_seconds
    verify_options = VerifyOptions(
        enable_analysis=True,
        enable_discovery=True,
        enable_execution=True,
        enable_diagnostics=True,
        enable_coverage=enable_coverage,
        enable_mutation=opts.deep,
        pytest_args=tuple(opts.pytest_args),
        mutation_max_mutants=DEFAULT_MUTATION_MAX_MUTANTS,
        mutation_max_per_file=DEFAULT_MUTATION_MAX_PER_FILE,
        mutation_max_files=DEFAULT_MUTATION_MAX_FILES,
        mutation_files=_mutation_files(analysis),
        mutation_timeout_seconds=mutation_timeout_seconds,
        timeout_seconds=float(opts.timeout_seconds),
        python_executable=python_executable,
        trusted_local=opts.trusted_local,
        discovery_options=discovery_options,
        precomputed_analysis=analysis,
    )
    verification = run_verification(backend, resolved, options=verify_options)

    mode = QuickstartMode.DEEP.value if opts.deep else QuickstartMode.STANDARD.value
    analysis_summary = _analysis_summary(verification, analysis)
    tests_summary = _tests_summary(verification, analysis)
    coverage_summary = _coverage_summary(
        verification,
        enable_coverage=enable_coverage,
        probe=probe,
    )
    mutation_summary = _mutation_summary(
        verification,
        deep=opts.deep,
        mutation_timeout_seconds=mutation_timeout_seconds,
    )
    next_steps = _next_steps(
        mode=mode,
        overall=verification.overall,
        analysis=analysis_summary,
        tests=tests_summary,
        coverage=coverage_summary,
        mutation=mutation_summary,
    )
    project = resolved.name or resolved.as_posix()
    return QuickstartReport(
        project=project,
        mode=mode,
        backend=backend.name,
        python_executable=python_executable,
        verification=verification,
        analysis=analysis_summary,
        tests=tests_summary,
        coverage=coverage_summary,
        mutation=mutation_summary,
        next_steps=next_steps,
    )


def _stage_data(stage: StageResult | None) -> dict[str, Any]:
    if stage is None:
        return {}
    return dict(stage.data)


def _int_value(mapping: dict[str, Any], key: str) -> int:
    value = mapping.get(key)
    return value if type(value) is int and value >= 0 else 0


def _string_value(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _analysis_summary(
    verification: VerificationReport, analysis: RepositoryAnalysis | None
) -> AnalysisSummary:
    stage = verification.stage("analysis")
    if stage is None:
        status = "unavailable"
        summary = "analysis stage was not reported"
        error = ""
        raw_statistics: dict[str, Any] = {}
    else:
        status = stage.status.value
        summary = stage.summary
        error = stage.error
        statistics = stage.data.get("statistics")
        raw_statistics = statistics if isinstance(statistics, dict) else {}

    diagnostics: tuple[dict[str, Any], ...] = ()
    skipped_paths: tuple[str, ...] = ()
    if analysis is not None:
        statistics_dict = analysis.statistics.to_dict()
        items = [item.to_dict() for item in analysis.diagnostics]
        for source_file in analysis.files:
            items.extend(item.to_dict() for item in source_file.diagnostics)
        diagnostics = tuple(items)
        skipped_paths = tuple(analysis.skipped_paths)
    else:
        statistics_dict = raw_statistics

    return AnalysisSummary(
        status=status,
        summary=summary,
        error=error,
        files_total=_int_value(statistics_dict, "files_total"),
        files_source=_int_value(statistics_dict, "files_source"),
        files_test=_int_value(statistics_dict, "files_test"),
        lines_total=_int_value(statistics_dict, "lines_total"),
        functions_total=_int_value(statistics_dict, "functions_total"),
        classes_total=_int_value(statistics_dict, "classes_total"),
        imports_total=_int_value(statistics_dict, "imports_total"),
        diagnostics_total=_int_value(statistics_dict, "diagnostics_total"),
        skipped_paths_total=_int_value(statistics_dict, "skipped_paths_total"),
        diagnostics=diagnostics,
        skipped_paths=skipped_paths,
    )


def _test_files(
    verification: VerificationReport, analysis: RepositoryAnalysis | None
) -> tuple[str, ...]:
    if analysis is not None:
        return tuple(
            item.path for item in analysis.files if item.kind is SourceKind.TEST
        )
    discovery = verification.stage("discovery")
    files = _stage_data(discovery).get("test_files")
    if isinstance(files, list):
        return tuple(item for item in files if isinstance(item, str))
    return ()


def _tests_summary(
    verification: VerificationReport, analysis: RepositoryAnalysis | None
) -> TestsSummary:
    stage = verification.stage("execution")
    test_files = _test_files(verification, analysis)
    if stage is None:
        return TestsSummary(
            status="skipped",
            summary="execution stage was not reported",
            test_files=test_files,
        )
    data = _stage_data(stage)
    raw_counts = data.get("counts")
    counts = raw_counts if isinstance(raw_counts, dict) else {}
    return TestsSummary(
        status=stage.status.value,
        summary=stage.summary,
        error=stage.error,
        passed=_int_value(counts, "passed"),
        failed=_int_value(counts, "failed"),
        skipped=_int_value(counts, "skipped"),
        xfail=_int_value(counts, "xfail"),
        xpass=_int_value(counts, "xpass"),
        errors=_int_value(counts, "error"),
        collection_errors=_int_value(data, "collection_errors"),
        report_complete=data.get("report_complete") is True,
        coverage_collected=data.get("coverage_collected") is True,
        test_files=test_files,
    )


def _coverage_gap_reason(
    verification: VerificationReport, probe: EnvironmentProbe
) -> str:
    if probe.attempted:
        if probe.executed:
            if (
                probe.pytest_available is not True
                and probe.coverage_available is not True
            ):
                return (
                    "pytest and coverage.py are not installed in the execution "
                    "environment"
                )
            if probe.pytest_available is not True:
                return (
                    "tests could not run because pytest is not installed in the "
                    "execution environment"
                )
            if probe.coverage_available is not True:
                return "coverage.py is not installed in the execution environment"
            return "coverage collection was not enabled"
        return (
            "execution environment probe failed: "
            f"{probe.error or 'backend unavailable'}"
        )
    analysis_stage = verification.stage("analysis")
    if analysis_stage is None or analysis_stage.status is not StageStatus.PASSED:
        return "coverage was not measured because static analysis did not pass"
    discovery_stage = verification.stage("discovery")
    if discovery_stage is None or discovery_stage.status is not StageStatus.PASSED:
        return "coverage was not measured because no test files were discovered"
    return "coverage was not measured because tests did not run"


def _coverage_summary(
    verification: VerificationReport,
    *,
    enable_coverage: bool,
    probe: EnvironmentProbe,
) -> CoverageSummary:
    if not enable_coverage:
        return CoverageSummary(
            status="not-measured",
            reason=_coverage_gap_reason(verification, probe),
        )
    stage = verification.stage("coverage")
    if stage is None:
        return CoverageSummary(
            status="not-measured", reason="coverage stage was not reported"
        )
    data = _stage_data(stage)
    raw_files = data.get("files")
    files_measured = len(raw_files) if isinstance(raw_files, list) else 0
    raw_sources = data.get("sources")
    sources = (
        tuple(item for item in raw_sources if isinstance(item, str))
        if isinstance(raw_sources, list)
        else ()
    )
    if stage.status is StageStatus.PASSED:
        raw_percent = data.get("percent")
        if isinstance(raw_percent, (int, float)) and not isinstance(raw_percent, bool):
            return CoverageSummary(
                status="measured",
                percent=float(raw_percent),
                files_measured=files_measured,
                sources=sources,
            )
        return CoverageSummary(
            status="not-measured",
            reason="no executable project lines were measured",
            files_measured=files_measured,
            sources=sources,
        )
    return CoverageSummary(
        status="not-measured",
        reason=stage.error or stage.summary or "coverage report is incomplete",
        files_measured=files_measured,
        sources=sources,
    )


def _mutation_counts(value: Any) -> dict[str, int]:
    if not isinstance(value, dict):
        return {}
    result: dict[str, int] = {}
    for key, item in sorted(value.items()):
        if isinstance(key, str) and type(item) is int and item >= 0:
            result[key] = item
    return result


def _mutation_summary(
    verification: VerificationReport,
    *,
    deep: bool,
    mutation_timeout_seconds: float = DEFAULT_MUTATION_TIMEOUT_SECONDS,
) -> MutationSummary:
    if not deep:
        return MutationSummary(
            enabled=False,
            status="skipped",
            reason="Standard mode does not run mutation testing; use --deep.",
        )
    budget: dict[str, Any] = {
        "max_mutants": DEFAULT_MUTATION_MAX_MUTANTS,
        "max_per_file": DEFAULT_MUTATION_MAX_PER_FILE,
        "max_files": DEFAULT_MUTATION_MAX_FILES,
        "timeout_seconds": mutation_timeout_seconds,
    }
    stage = verification.stage("mutation")
    if stage is None:
        return MutationSummary(
            enabled=True,
            status="blocked",
            budget=budget,
            reason="mutation stage was not reported",
        )
    data = _stage_data(stage)
    report = dict(data) if data else None
    counts = _mutation_counts(data.get("counts"))
    raw_score = data.get("score")
    score = (
        float(raw_score)
        if isinstance(raw_score, (int, float)) and not isinstance(raw_score, bool)
        else None
    )
    killed = counts.get("killed", 0)
    survived = counts.get("survived", 0)
    unresolved = sum(counts.get(name, 0) for name in _UNRESOLVED_MUTANT_STATUSES)
    evaluated = killed + survived + unresolved

    raw_budget = data.get("budget")
    if isinstance(raw_budget, dict):
        for key in ("max_mutants", "max_per_file", "timeout_seconds"):
            if key in raw_budget:
                budget[key] = raw_budget[key]

    if stage.status is StageStatus.PASSED and score is not None:
        return MutationSummary(
            enabled=True,
            status="completed",
            score=score,
            evaluated=evaluated,
            unresolved=unresolved,
            counts=counts,
            budget=budget,
            report=report,
        )
    if stage.status is StageStatus.SKIPPED:
        return MutationSummary(
            enabled=True,
            status="blocked",
            counts=counts,
            budget=budget,
            reason=stage.summary,
            error=stage.error,
            report=report,
        )
    if stage.status is StageStatus.INCONCLUSIVE:
        return MutationSummary(
            enabled=True,
            status="inconclusive",
            score=score,
            evaluated=evaluated,
            unresolved=unresolved,
            counts=counts,
            budget=budget,
            reason=stage.summary,
            error=stage.error or _string_value(data.get("error")),
            report=report,
        )
    if stage.status is StageStatus.INFRASTRUCTURE_ERROR:
        return MutationSummary(
            enabled=True,
            status="blocked",
            counts=counts,
            budget=budget,
            reason=stage.error or stage.summary,
            error=stage.error,
            report=report,
        )
    return MutationSummary(
        enabled=True,
        status="failed",
        evaluated=evaluated,
        unresolved=unresolved,
        counts=counts,
        budget=budget,
        reason=(
            _string_value(data.get("error"))
            or stage.error
            or stage.summary
            or "mutation testing failed"
        ),
        error=stage.error or _string_value(data.get("error")),
        report=report,
    )


def _next_steps(
    *,
    mode: str,
    overall: OverallStatus,
    analysis: AnalysisSummary,
    tests: TestsSummary,
    coverage: CoverageSummary,
    mutation: MutationSummary,
) -> tuple[str, ...]:
    steps: list[str] = []
    if analysis.status == "failed":
        steps.append(
            "Fix the static analysis diagnostics shown above; run "
            "'catch analyze . --format json' from the project root for the "
            "complete list."
        )
    elif analysis.status == "infrastructure-error":
        steps.append(
            "Static analysis could not run; inspect the analysis error above and retry."
        )

    lowered_test_summary = tests.summary.lower()
    if tests.status == "failed":
        steps.append(
            "Fix the failing tests; run 'catch sentinel . --format text' with "
            "the same backend options for grouped failure diagnostics."
        )
    elif tests.status == "infrastructure-error":
        if "dependency" in lowered_test_summary or "not installed" in (
            tests.error.lower()
        ):
            steps.append(
                "Tests could not run because pytest is not installed in the "
                "execution environment; install it there (CATCH does not "
                "install packages automatically)."
            )
        else:
            steps.append(
                "Tests could not run because the execution environment is "
                "unavailable. For a repository you trust, rerun with "
                "'--backend local --trust-local'; otherwise configure the "
                "Docker backend (see README)."
            )
    elif tests.status == "skipped":
        if not tests.test_files:
            steps.append(
                "No tests were discovered. Add pytest tests named test_*.py or "
                "*_test.py, or configure your test layout, then rerun."
            )
        elif analysis.status != "failed":
            steps.append(
                "Tests were skipped because an earlier verification stage did "
                "not pass; resolve the earlier failures and rerun."
            )
    elif tests.status == "inconclusive":
        steps.append(
            "The test report was incomplete or inconclusive; inspect the TESTS "
            "section and rerun after fixing the reported problem."
        )

    if coverage.status != "measured":
        lowered_reason = coverage.reason.lower()
        if "coverage.py is not installed" in lowered_reason or (
            "pytest and coverage.py are not installed" in lowered_reason
        ):
            steps.append(
                "Coverage was not measured because coverage.py is not available "
                "in the execution environment; install it there (CATCH does not "
                "install packages automatically)."
            )
        elif "probe failed" in lowered_reason:
            steps.append(
                "Coverage was not measured because the execution environment "
                "probe failed; resolve the backend or interpreter problem and "
                "rerun."
            )
        elif "no executable" in lowered_reason and tests.status in (
            "passed",
            "failed",
            "inconclusive",
        ):
            steps.append(
                "Coverage was not measured because no executable project lines "
                "were reported; verify that the tests import project modules."
            )

    if mode == QuickstartMode.DEEP.value:
        if mutation.status == "blocked":
            if tests.status == "failed":
                steps.append(
                    "Mutation testing was skipped because the baseline tests "
                    "did not pass. Fix the failing tests and rerun with --deep."
                )
            elif tests.status == "infrastructure-error" or (
                tests.status == "skipped" and not tests.test_files
            ):
                steps.append(
                    "Mutation testing was skipped because no permitted "
                    "execution backend is available. Use the existing advanced "
                    "mutation command ('catch mutate .' with an approved "
                    "backend) after the baseline checks pass."
                )
            elif analysis.status != "passed":
                steps.append(
                    "Mutation testing was skipped because static analysis did "
                    "not pass. Resolve the analysis diagnostics, then rerun "
                    "with --deep."
                )
            else:
                steps.append(
                    "Mutation testing was skipped because a required baseline "
                    "stage did not pass. Review the reason above and rerun "
                    "with --deep after resolving it."
                )
        elif mutation.status == "failed":
            baseline = (mutation.report or {}).get("baseline")
            baseline_outcome = (
                baseline.get("outcome") if isinstance(baseline, dict) else None
            )
            if baseline_outcome == "timeout" or "timed out" in mutation.reason.lower():
                timeout = mutation.budget.get("timeout_seconds")
                after = (
                    f" after {timeout:g} seconds"
                    if isinstance(timeout, (int, float))
                    and not isinstance(timeout, bool)
                    else ""
                )
                steps.append(
                    f"Mutation baseline timed out{after}; rerun with a larger "
                    "--timeout (for example, --timeout 180) or reduce baseline "
                    "test runtime."
                )
            elif "baseline" in mutation.reason.lower():
                steps.append(
                    "Mutation testing did not complete because the baseline "
                    "tests failed. Fix the baseline tests and rerun with --deep."
                )
            else:
                steps.append(
                    "Mutation testing failed a safety or execution check; do "
                    "not rely on its results. Inspect the MUTATION section and "
                    "rerun in a disposable copy."
                )
        elif mutation.status == "inconclusive":
            steps.append(
                "Mutation testing produced no evaluable mutants; ensure the "
                "project has mutable source files and passing tests, then "
                "rerun with --deep."
            )
        elif (
            mutation.status == "completed"
            and mutation.score is not None
            and mutation.score < 100.0
        ):
            steps.append(
                "Review surviving mutants in the JSON mutation report and add "
                "targeted tests to strengthen assertions."
            )

    if overall is OverallStatus.PASSED and not steps:
        if mode == QuickstartMode.STANDARD.value:
            steps.append(
                "Optional: run 'catch . --deep' for bounded mutation analysis."
            )
        else:
            steps.append(
                "No required action. Review the JSON report for per-file "
                "coverage and mutant details."
            )
    if overall is not OverallStatus.PASSED and not steps:
        steps.append(
            "Review the verification section and rerun with '--format json' "
            "for complete details."
        )
    return tuple(steps)


def _safe_text(value: Any) -> str:
    text = "" if value is None else str(value)
    return "".join(char if char.isprintable() else ascii(char)[1:-1] for char in text)


def _display_status(status: str) -> str:
    labels = {
        "passed": "Passed",
        "failed": "Failed",
        "skipped": "Skipped",
        "inconclusive": "Inconclusive",
        "infrastructure-error": "Unavailable",
        "unsupported": "Unsupported",
        "measured": "Measured",
        "not-measured": "Not measured",
        "completed": "Completed",
        "blocked": "Blocked",
        "unavailable": "Unavailable",
    }
    return labels.get(status, _safe_text(status))


def _display_overall(overall: OverallStatus) -> str:
    labels = {
        OverallStatus.PASSED: "Passed",
        OverallStatus.FAILED: "Failed",
        OverallStatus.INCONCLUSIVE: "Inconclusive",
        OverallStatus.INFRASTRUCTURE_ERROR: "Infrastructure error",
    }
    return labels[overall]


def _format_percent(value: float) -> str:
    return f"{value:.1f}%"


def _format_analysis_diagnostic(item: dict[str, Any]) -> str:
    category = _safe_text(item.get("category", "diagnostic"))
    path = item.get("path")
    location = _safe_text(path) if isinstance(path, str) and path else "<repository>"
    line = item.get("line")
    if type(line) is int and line > 0:
        location += f":{line}"
        column = item.get("column")
        if type(column) is int and column > 0:
            location += f":{column}"
    message = _safe_text(item.get("message", ""))
    return f"  [{category}] {location}: {message}"


def _test_diagnostic_items(verification: VerificationReport) -> list[dict[str, Any]]:
    stage = verification.stage("diagnostics")
    report = _stage_data(stage).get("report")
    if not isinstance(report, dict):
        return []
    items = report.get("items")
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict)]


def _format_test_diagnostic(item: dict[str, Any]) -> str:
    category = _safe_text(item.get("category", "failure"))
    test_id = _safe_text(item.get("test_id", "<unknown test>"))
    exception_type = _safe_text(item.get("exception_type", ""))
    location = item.get("location")
    detail = f": {exception_type}" if exception_type else ""
    where = (
        f" at {_safe_text(location)}" if isinstance(location, str) and location else ""
    )
    return f"    [{category}] {test_id}{detail}{where}"


def render_quickstart_text(report: QuickstartReport) -> str:
    """Render an escaped, ANSI-free terminal report from a QuickstartReport."""
    lines = [
        "CATCH - Project Health Check",
        "",
        f"Project: {_safe_text(report.project)}",
        f"Mode: {report.mode.capitalize()}",
        f"Backend: {_safe_text(report.backend)}",
        "",
        "ANALYSIS",
        f"  Status: {_display_status(report.analysis.status)}",
        (
            f"  Python files: {report.analysis.files_total} "
            f"(source: {report.analysis.files_source}, "
            f"tests: {report.analysis.files_test})"
        ),
        f"  Diagnostics: {report.analysis.diagnostics_total}",
    ]
    diagnostics = list(report.analysis.diagnostics)
    for item in diagnostics[:10]:
        lines.append(_format_analysis_diagnostic(item))
    if len(diagnostics) > 10:
        lines.append(
            f"  ... {len(diagnostics) - 10} more diagnostic(s); "
            "use --format json for all"
        )
    if report.analysis.error:
        lines.append(f"  Error: {_safe_text(report.analysis.error)}")

    lines.extend(["", "TESTS"])
    tests = report.tests
    lines.append(f"  Status: {_display_status(tests.status)}")
    if tests.status in ("passed", "failed", "inconclusive"):
        lines.append(f"  Passed: {tests.passed}")
        lines.append(f"  Failed: {tests.failed}")
        lines.append(f"  Skipped: {tests.skipped}")
        lines.append(f"  Errors: {tests.errors}")
        if tests.collection_errors:
            lines.append(f"  Collection errors: {tests.collection_errors}")
    if tests.status not in ("passed", "failed") and tests.summary:
        lines.append(f"  Reason: {_safe_text(tests.summary)}")
    if tests.error and tests.error != tests.summary:
        lines.append(f"  Error: {_safe_text(tests.error)}")
    if tests.status == "failed":
        failure_items = _test_diagnostic_items(report.verification)
        if failure_items:
            lines.append("  Failure diagnostics:")
            for item in failure_items[:5]:
                lines.append(_format_test_diagnostic(item))
            if len(failure_items) > 5:
                lines.append(
                    f"    ... {len(failure_items) - 5} more failure(s); "
                    "use --format json for details"
                )

    lines.extend(["", "COVERAGE"])
    coverage = report.coverage
    if coverage.status == "measured" and coverage.percent is not None:
        suffix = "file" if coverage.files_measured == 1 else "files"
        lines.append(
            f"  Line coverage: {_format_percent(coverage.percent)} "
            f"({coverage.files_measured} {suffix} measured)"
        )
        if coverage.sources:
            lines.append("  Source: " + _safe_text(", ".join(coverage.sources)))
    else:
        lines.append("  Coverage: Not measured")
        if coverage.reason:
            lines.append(f"  Reason: {_safe_text(coverage.reason)}")

    lines.extend(["", "VERIFICATION"])
    verification = report.verification
    lines.append(f"  Status: {_display_overall(verification.overall)}")
    failed_gates = [gate for gate in verification.gates if not gate.passed]
    passed_count = len(verification.gates) - len(failed_gates)
    lines.append(f"  Gates: {passed_count} passed, {len(failed_gates)} failed")
    for gate in failed_gates[:5]:
        lines.append(f"  [FAIL] {_safe_text(gate.name)}: {_safe_text(gate.message)}")
    if len(failed_gates) > 5:
        lines.append(
            f"  ... {len(failed_gates) - 5} more failed gate(s); "
            "use --format json for details"
        )

    lines.extend(["", "MUTATION"])
    mutation = report.mutation
    lines.append(f"  Status: {_display_status(mutation.status)}")
    if mutation.enabled:
        timeout = mutation.budget.get("timeout_seconds")
        if isinstance(timeout, (int, float)) and not isinstance(timeout, bool):
            lines.append(f"  Mutation timeout: {timeout:g}s")
    if not mutation.enabled:
        lines.append(f"  Reason: {_safe_text(mutation.reason)}")
    elif mutation.status == "completed" and mutation.score is not None:
        lines.append(f"  Mutants evaluated: {mutation.evaluated}")
        lines.append(f"  Killed: {mutation.counts.get('killed', 0)}")
        lines.append(f"  Survived: {mutation.counts.get('survived', 0)}")
        lines.append(f"  Unresolved: {mutation.unresolved}")
        lines.append(f"  Mutation score: {_format_percent(mutation.score)}")
        skipped_budget = mutation.counts.get("skipped", 0)
        if skipped_budget:
            lines.append(f"  Skipped by budget: {skipped_budget}")
    else:
        lines.append("  Mutation score: Not available")
        if mutation.reason:
            lines.append(f"  Reason: {_safe_text(mutation.reason)}")
        if mutation.error and mutation.error != mutation.reason:
            lines.append(f"  Error: {_safe_text(mutation.error)}")

    lines.extend(
        [
            "",
            "OVERALL",
            f"  Status: {_safe_text(report.status.upper())}",
        ]
    )
    if report.next_steps:
        lines.extend(["", "NEXT STEPS"])
        for index, step in enumerate(report.next_steps, start=1):
            lines.append(f"  {index}. {_safe_text(step)}")
    return "\n".join(lines)
