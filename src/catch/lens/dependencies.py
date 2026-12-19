"""Additive Lens dependency analysis: module index, imports, graph and SCCs."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from catch.lens.analyzer import analyze_repository
from catch.lens.circular import CircularDependencies, find_circular_dependencies
from catch.lens.discovery import DiscoveryOptions
from catch.lens.graph import DependencyGraph, build_dependency_graph
from catch.lens.imports import ImportResolutionResult, resolve_imports
from catch.lens.models import RepositoryAnalysis
from catch.lens.modules import ModuleIndex, ModuleIndexOptions, build_module_index


@dataclass(frozen=True)
class DependencyAnalysis:
    repository: RepositoryAnalysis
    module_index: ModuleIndex
    imports: ImportResolutionResult
    graph: DependencyGraph
    circular: CircularDependencies

    def to_dict(self) -> dict[str, Any]:
        return {
            "repository": self.repository.to_dict(),
            "module_index": self.module_index.to_dict(),
            "imports": self.imports.to_dict(),
            "graph": self.graph.to_dict(),
            "circular": self.circular.to_dict(),
        }


def analyze_dependencies(
    root: Path | str,
    *,
    discovery_options: DiscoveryOptions | None = None,
    module_options: ModuleIndexOptions | None = None,
) -> DependencyAnalysis:
    """Analyze repository-local dependencies without importing repository code."""
    repository = analyze_repository(root, options=discovery_options)
    index = build_module_index(repository.files, module_options)
    imports = resolve_imports(repository, index)
    graph = build_dependency_graph(index, imports)
    return DependencyAnalysis(
        repository, index, imports, graph, find_circular_dependencies(graph)
    )
