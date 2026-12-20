"""Repository-wide Phase 2B facts with the existing safe discovery/read policy."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from catch.lens.cache import AnalysisCache
from catch.lens.control_flow import ControlFlowAnalysis
from catch.lens.discovery import (
    DiscoveryOptions,
    discover_python_files,
    relative_posix,
    validate_root,
)
from catch.lens.models import Diagnostic
from catch.lens.parser import parse_file


@dataclass(frozen=True)
class FileControlFlow:
    path: str
    analysis: ControlFlowAnalysis | None
    diagnostics: tuple[Diagnostic, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "analysis": None if self.analysis is None else self.analysis.to_dict(),
            "diagnostics": [item.to_dict() for item in self.diagnostics],
        }


@dataclass(frozen=True)
class RepositoryControlFlow:
    files: tuple[FileControlFlow, ...]
    diagnostics: tuple[Diagnostic, ...]
    threshold: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "threshold": self.threshold,
            "files": [item.to_dict() for item in self.files],
            "diagnostics": [item.to_dict() for item in self.diagnostics],
        }


def analyze_repository_control_flow(
    root: Path | str,
    *,
    threshold: int = 10,
    options: DiscoveryOptions | None = None,
    cache: AnalysisCache | None = None,
) -> RepositoryControlFlow:
    """Use the existing bounded, no-follow parser; never execute target code."""
    if threshold < 1:
        raise ValueError("threshold must be positive")
    resolved_root = validate_root(root)
    active_options = options or DiscoveryOptions()
    discovery = discover_python_files(resolved_root, active_options)
    files: list[FileControlFlow] = []
    for path in discovery.files:
        relative = relative_posix(path, resolved_root)
        parsed = parse_file(
            path,
            relative,
            active_options.max_file_bytes,
            root=resolved_root,
            cache=cache,
        )
        flow = parsed.control_flow
        if flow is not None and flow.threshold != threshold:
            from catch.lens.control_flow import ComplexityFact

            flow = ControlFlowAnalysis(
                flow.facts,
                tuple(
                    ComplexityFact(
                        f.qualified_name,
                        f.line,
                        f.end_line,
                        f.is_async,
                        f.complexity,
                        threshold,
                    )
                    for f in flow.functions
                ),
                flow.module_complexity,
                threshold,
            )
        files.append(FileControlFlow(relative, flow, parsed.diagnostics))
    return RepositoryControlFlow(tuple(files), discovery.diagnostics, threshold)
