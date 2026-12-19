"""Iterative strongly connected components and cycle groups for Lens graphs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from catch.lens.graph import DependencyGraph


@dataclass(frozen=True)
class CircularDependencies:
    """SCCs are sorted internally and lexicographically for reproducibility."""

    components: tuple[tuple[str, ...], ...]
    cycles: tuple[tuple[str, ...], ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "components": [list(group) for group in self.components],
            "cycles": [list(group) for group in self.cycles],
        }


def find_circular_dependencies(graph: DependencyGraph) -> CircularDependencies:
    """Kosaraju SCC using explicit DFS stacks, avoiding Python recursion limits.

    A cycle is represented by its cyclic SCC (not an enumerated simple cycle).
    Possible/ambiguous edges are excluded from confirmed cycles.
    """
    adjacency: dict[str, set[str]] = {node: set() for node in graph.nodes}
    reverse: dict[str, set[str]] = {node: set() for node in graph.nodes}
    for edge in graph.edges:
        if edge.source in adjacency and edge.target in adjacency:
            adjacency[edge.source].add(edge.target)
            reverse[edge.target].add(edge.source)

    seen: set[str] = set()
    order: list[str] = []
    for start in sorted(adjacency):
        if start in seen:
            continue
        seen.add(start)
        stack = [(start, iter(sorted(adjacency[start])))]
        while stack:
            node, children = stack[-1]
            child = next(children, None)
            if child is None:
                order.append(node)
                stack.pop()
            elif child not in seen:
                seen.add(child)
                stack.append((child, iter(sorted(adjacency[child]))))

    visited: set[str] = set()
    components: list[tuple[str, ...]] = []
    for start in reversed(order):
        if start in visited:
            continue
        visited.add(start)
        pending = [start]
        component: list[str] = []
        while pending:
            node = pending.pop()
            component.append(node)
            for neighbor in sorted(reverse[node], reverse=True):
                if neighbor not in visited:
                    visited.add(neighbor)
                    pending.append(neighbor)
        components.append(tuple(sorted(component)))

    result = tuple(sorted(components))
    cycles = tuple(
        group
        for group in result
        if len(group) > 1 or group[0] in adjacency[group[0]]
    )
    return CircularDependencies(result, cycles)
