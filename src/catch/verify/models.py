"""Typed models for unified CATCH verification."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

from catch.intelligence.provider import AIProvider
from catch.lens.discovery import DiscoveryOptions
from catch.lens.models import RepositoryAnalysis

VERIFY_SCHEMA_VERSION = 1


class StageStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"
    UNSUPPORTED = "unsupported"
    INCONCLUSIVE = "inconclusive"
    INFRASTRUCTURE_ERROR = "infrastructure-error"


class OverallStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    INCONCLUSIVE = "inconclusive"
    INFRASTRUCTURE_ERROR = "infrastructure-error"


@dataclass(frozen=True, slots=True)
class GateOutcome:
    name: str
    passed: bool
    message: str
    observed: Any = None
    threshold: Any = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "passed": self.passed,
            "message": self.message,
            "observed": self.observed,
            "threshold": self.threshold,
        }


@dataclass(frozen=True, slots=True)
class StageResult:
    name: str
    status: StageStatus
    summary: str
    data: dict[str, Any] = field(default_factory=dict)
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status.value,
            "summary": self.summary,
            "error": self.error,
            "data": self.data,
        }


@dataclass(frozen=True, slots=True)
class VerificationReport:
    root: str
    backend: str
    overall: OverallStatus
    stages: tuple[StageResult, ...]
    gates: tuple[GateOutcome, ...]
    notes: tuple[str, ...] = ()

    @property
    def complete(self) -> bool:
        return self.overall is OverallStatus.PASSED

    @property
    def ok(self) -> bool:
        return self.overall is OverallStatus.PASSED

    def stage(self, name: str) -> StageResult | None:
        for stage in self.stages:
            if stage.name == name:
                return stage
        return None

    def to_dict(self) -> dict[str, Any]:
        counts = {status.value: 0 for status in StageStatus}
        for stage in self.stages:
            counts[stage.status.value] += 1
        return {
            "schema_version": VERIFY_SCHEMA_VERSION,
            "root": self.root,
            "backend": self.backend,
            "overall": self.overall.value,
            "complete": self.complete,
            "stage_counts": counts,
            "stages": [stage.to_dict() for stage in self.stages],
            "gates": [gate.to_dict() for gate in self.gates],
            "notes": list(self.notes),
        }


@dataclass(frozen=True, slots=True)
class VerifyOptions:
    enable_analysis: bool = True
    enable_discovery: bool = True
    enable_selection: bool = False
    enable_execution: bool = True
    enable_diagnostics: bool = True
    enable_coverage: bool = False
    enable_mutation: bool = False
    enable_generated_tests: bool = False
    enable_ai: bool = False
    generated_tests: tuple[str, ...] = ()
    selection_mode: str = "conservative"
    base: str | None = None
    evidence_path: Path | None = None
    source: str | None = None
    pytest_args: tuple[str, ...] = ()
    mutation_max_mutants: int = 10
    mutation_max_per_file: int = 10
    mutation_max_files: int = 50
    mutation_files: tuple[str, ...] | None = None
    mutation_timeout_seconds: float = 60.0
    timeout_seconds: float = 300.0
    python_executable: str = "python"
    trusted_local: bool = False
    max_test_failures: int = 0
    max_collection_errors: int = 0
    min_coverage: float | None = None
    min_mutation_score: float | None = None
    fail_on_infrastructure: bool = True
    require_complete: bool = True
    ai_provider: AIProvider | None = None
    ai_timeout_seconds: float = 30.0
    discovery_options: DiscoveryOptions | None = None
    precomputed_analysis: RepositoryAnalysis | None = None

    def __post_init__(self) -> None:
        for name in (
            "max_test_failures",
            "max_collection_errors",
            "mutation_max_mutants",
            "mutation_max_per_file",
            "mutation_max_files",
        ):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        for name in (
            "mutation_max_mutants",
            "mutation_max_per_file",
            "mutation_max_files",
        ):
            if getattr(self, name) < 1:
                raise ValueError(f"{name} must be positive")
        for name in ("min_coverage", "min_mutation_score"):
            bound = getattr(self, name)
            if bound is not None and not (0.0 <= bound <= 100.0):
                raise ValueError(f"{name} must be between 0 and 100")
        if self.selection_mode not in ("full", "conservative", "optimized"):
            raise ValueError("Unsupported selection mode")
        if self.pytest_args and any("\x00" in arg for arg in self.pytest_args):
            raise ValueError("Invalid pytest argument")
        if self.source is not None and (
            not self.source
            or self.source.startswith(("/", "\\"))
            or ":" in self.source
            or "\x00" in self.source
            or any(part == ".." for part in self.source.replace("\\", "/").split("/"))
        ):
            raise ValueError("Coverage source must be within the repository")
        if (
            not math.isfinite(self.timeout_seconds)
            or not math.isfinite(self.mutation_timeout_seconds)
            or not math.isfinite(self.ai_timeout_seconds)
            or self.timeout_seconds <= 0
            or self.mutation_timeout_seconds <= 0
            or self.ai_timeout_seconds <= 0
        ):
            raise ValueError("Timeouts must be positive and finite")
        for relative in self.generated_tests:
            if (
                not relative
                or relative.startswith(("/", "\\"))
                or ":" in relative
                or "\\" in relative
                or any(part in ("", ".", "..") for part in relative.split("/"))
            ):
                raise ValueError("Generated test path must be repository-relative")
