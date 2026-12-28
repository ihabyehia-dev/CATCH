from dataclasses import dataclass
from math import isfinite
from pathlib import Path
from typing import Any

from catch.runtime.enums import ExecutionOutcome

RUNTIME_SCHEMA_VERSION = 1


@dataclass(frozen=True, slots=True)
class ExecutionBudget:
    max_snapshot_bytes: int = 536870912
    max_snapshot_entries: int = 50000
    timeout_seconds: float = 300.0
    max_output_bytes: int = 1048576
    memory_bytes: int = 2147483648
    cpu_limit: float = 1.0
    max_processes: int = 64

    def __post_init__(self) -> None:
        if self.max_snapshot_bytes <= 0:
            raise ValueError("Invalid snapshot size limit")
        if self.max_snapshot_entries <= 0:
            raise ValueError("Invalid snapshot entry limit")
        if not isfinite(self.timeout_seconds) or self.timeout_seconds <= 0:
            raise ValueError("Invalid execution timeout")
        if self.max_output_bytes <= 0:
            raise ValueError("Invalid output limit")
        if self.memory_bytes <= 0:
            raise ValueError("Invalid memory limit")
        if not isfinite(self.cpu_limit) or self.cpu_limit <= 0:
            raise ValueError("Invalid CPU limit")
        if self.max_processes <= 0:
            raise ValueError("Invalid process limit")

    def to_dict(self) -> dict[str, int | float]:
        return {
            "max_snapshot_bytes": self.max_snapshot_bytes,
            "max_snapshot_entries": self.max_snapshot_entries,
            "timeout_seconds": self.timeout_seconds,
            "max_output_bytes": self.max_output_bytes,
            "memory_bytes": self.memory_bytes,
            "cpu_limit": self.cpu_limit,
            "max_processes": self.max_processes,
        }


@dataclass(frozen=True, slots=True)
class ExecutionRequest:
    root: Path
    argv: tuple[str, ...]
    budget: ExecutionBudget = ExecutionBudget()
    trusted_local: bool = False
    isolated_pytest: bool = False
    snapshot_source: bool = False

    def __post_init__(self) -> None:
        if not self.argv or not self.argv[0]:
            raise ValueError("Execution command cannot be empty")
        if any("\x00" in arg for arg in self.argv):
            raise ValueError("Command contains null bytes")

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": RUNTIME_SCHEMA_VERSION,
            "root": self.root.as_posix(),
            "argv": list(self.argv),
            "budget": self.budget.to_dict(),
            "trusted_local": self.trusted_local,
            "isolated_pytest": self.isolated_pytest,
            "snapshot_source": self.snapshot_source,
        }


@dataclass(frozen=True, slots=True)
class ExecutionResult:
    outcome: ExecutionOutcome
    exit_code: int | None = None
    stdout: str = ""
    stderr: str = ""
    duration_seconds: float = 0.0
    backend: str = ""
    output_truncated: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": RUNTIME_SCHEMA_VERSION,
            "outcome": self.outcome.value,
            "exit_code": self.exit_code,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "duration_seconds": self.duration_seconds,
            "backend": self.backend,
            "output_truncated": self.output_truncated,
        }
