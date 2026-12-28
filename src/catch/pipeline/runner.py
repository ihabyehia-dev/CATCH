"""Compose Lens and Scope without changing their execution security boundaries."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from catch.lens import RepositoryAnalysis, analyze_repository
from catch.lens.discovery import DiscoveryOptions, validate_root
from catch.runtime.backends.base import ExecutionBackend
from catch.runtime.models import ExecutionBudget
from catch.scope import CoverageResult, run_coverage

PIPELINE_SCHEMA_VERSION = 1


@dataclass(frozen=True, slots=True)
class PipelineResult:
    """Immutable report; incomplete stages are represented explicitly."""

    root: str
    backend: str
    analysis: RepositoryAnalysis | None
    coverage: CoverageResult | None
    analysis_error: str = ""
    coverage_error: str = ""

    @property
    def complete(self) -> bool:
        return (
            self.analysis is not None
            and not self.analysis.has_diagnostics
            and not self.analysis_error
            and self.coverage is not None
            and self.coverage.report_complete
            and not self.coverage_error
        )

    @property
    def tests_passed(self) -> bool | None:
        if self.coverage is None or not self.coverage.report_complete:
            return None
        return self.coverage.execution.exit_code == 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": PIPELINE_SCHEMA_VERSION,
            "project": {"root": self.root},
            "backend": self.backend,
            "complete": self.complete,
            "tests_passed": self.tests_passed,
            "analysis": self.analysis.to_dict() if self.analysis is not None else None,
            "coverage": self.coverage.to_dict() if self.coverage is not None else None,
            "errors": {
                "analysis": self.analysis_error,
                "coverage": self.coverage_error,
            },
        }


def run_pipeline(
    backend: ExecutionBackend,
    root: Path,
    *,
    source: str | None = None,
    args: tuple[str, ...] = (),
    budget: ExecutionBudget | None = None,
    trusted_local: bool = False,
    python_executable: str = "python",
    options: DiscoveryOptions | None = None,
) -> PipelineResult:
    """Run static analysis and coverage independently, retaining partial evidence.

    The coverage runner already collects structured pytest results in the same
    instrumented execution; running pytest twice would duplicate side effects.
    """
    resolved = validate_root(root)
    if backend.name == "local" and not trusted_local:
        raise ValueError(
            "Local execution requires explicit --trust-local authorization"
        )
    analysis: RepositoryAnalysis | None = None
    coverage: CoverageResult | None = None
    analysis_error = ""
    coverage_error = ""
    try:
        analysis = analyze_repository(resolved, options=options)
    except Exception as exc:
        analysis_error = f"{type(exc).__name__}: {exc}"
    try:
        coverage = run_coverage(
            backend,
            resolved,
            source=source,
            args=args,
            budget=budget,
            trusted_local=trusted_local,
            python_executable=python_executable,
        )
        coverage_error = coverage.error
    except (ValueError, OSError, RuntimeError) as exc:
        coverage_error = f"{type(exc).__name__}: {exc}"
    return PipelineResult(
        root=".",
        backend=backend.name,
        analysis=analysis,
        coverage=coverage,
        analysis_error=analysis_error,
        coverage_error=coverage_error,
    )
