"""Deterministic, conservative internal dependency graph from static imports.

Edges describe possible local module dependencies, not runtime import behavior.
Ambiguous resolutions are retained separately and never treated as certain edges.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from catch.lens.imports import ImportResolutionResult, ImportResolutionStatus
from catch.lens.modules import ModuleIndex


@dataclass(frozen=True)
class DependencyEdge:
    source: str
    target: str

    def to_dict(self) -> dict[str, str]:
        return {"source": self.source, "target": self.target}


@dataclass(frozen=True)
class DependencyGraph:
    nodes: tuple[str, ...]
    edges: tuple[DependencyEdge, ...]
    possible_edges: tuple[DependencyEdge, ...]
    unresolved_imports: int
    invalid_relative_imports: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "nodes": list(self.nodes),
            "edges": [edge.to_dict() for edge in self.edges],
            "possible_edges": [edge.to_dict() for edge in self.possible_edges],
            "unresolved_imports": self.unresolved_imports,
            "invalid_relative_imports": self.invalid_relative_imports,
        }

    def dependencies_of(self, name: str) -> tuple[str, ...]:
        return tuple(edge.target for edge in self.edges if edge.source == name)

    def dependents_of(self, name: str) -> tuple[str, ...]:
        return tuple(edge.source for edge in self.edges if edge.target == name)


def build_dependency_graph(
    index: ModuleIndex, resolutions: ImportResolutionResult
) -> DependencyGraph:
    """Create certain edges only for unambiguous imports and source modules.

    Namespace packages are included as nodes for reference, but cannot be
    source nodes because they have no Python source file.
    """
    nodes = tuple(sorted(index.active_module_names))
    node_set = set(nodes)
    certain: set[tuple[str, str]] = set()
    possible: set[tuple[str, str]] = set()
    unresolved = 0
    invalid_relative = 0
    for item in resolutions.resolutions:
        if item.status is ImportResolutionStatus.UNRESOLVED:
            unresolved += 1
        elif item.status is ImportResolutionStatus.INVALID_RELATIVE:
            invalid_relative += 1
        if item.importer not in node_set:
            continue
        importer_entry = index.entry(item.importer)
        ambiguous_source = (
            importer_entry is not None and importer_entry.is_ambiguous
        )
        if item.status in (
            ImportResolutionStatus.RESOLVED,
            ImportResolutionStatus.AMBIGUOUS,
        ):
            uncertain_targets = set(item.ambiguous_targets)
            uncertain_targets.update(item.possible_targets)
            for target in item.targets:
                if target not in node_set:
                    continue
                pair = (item.importer, target)
                if (
                    ambiguous_source
                    or item.status is ImportResolutionStatus.AMBIGUOUS
                    or target in uncertain_targets
                ):
                    possible.add(pair)
                else:
                    certain.add(pair)
    possible.difference_update(certain)
    return DependencyGraph(
        nodes,
        tuple(DependencyEdge(*pair) for pair in sorted(certain)),
        tuple(DependencyEdge(*pair) for pair in sorted(possible)),
        unresolved,
        invalid_relative,
    )
