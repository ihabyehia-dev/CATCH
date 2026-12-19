"""Phase 2A integration and cycle regression coverage."""

from __future__ import annotations

import json

from catch.lens import analyze_dependencies
from catch.lens.circular import find_circular_dependencies
from catch.lens.graph import DependencyEdge, DependencyGraph
from catch.lens.imports import ImportResolutionStatus
from catch.lens.modules import ModuleIndexOptions


def write(root, name: str, text: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_local_cycle_and_external_import_are_distinguished(tmp_path):
    write(tmp_path, "src/pkg/__init__.py", "")
    write(tmp_path, "src/pkg/a.py", "import pkg.b\nimport os\n")
    write(tmp_path, "src/pkg/b.py", "import pkg.a\n")
    result = analyze_dependencies(tmp_path)
    edges = {(edge.source, edge.target) for edge in result.graph.edges}
    assert ("pkg.a", "pkg.b") in edges
    assert ("pkg.b", "pkg.a") in edges
    assert ("pkg.a", "os") not in edges
    assert result.circular.cycles == (("pkg.a", "pkg.b"),)
    assert result.graph.unresolved_imports == 1
    assert result.imports.statistics.unresolved_total == 1
    assert json.loads(json.dumps(result.to_dict())) == result.to_dict()


def test_acyclic_diamond_and_deduplicated_edges(tmp_path):
    write(tmp_path, "a.py", "import b\nimport b\nimport c\n")
    write(tmp_path, "b.py", "import d\n")
    write(tmp_path, "c.py", "import d\n")
    write(tmp_path, "d.py", "")
    result = analyze_dependencies(tmp_path)
    assert result.circular.cycles == ()
    assert result.graph.dependencies_of("a") == ("b", "c")
    assert result.graph.dependents_of("d") == ("b", "c")
    assert len(result.graph.edges) == 4
    assert result.circular.components == (("a",), ("b",), ("c",), ("d",))


def test_invalid_relative_import_not_mistaken_for_cycle(tmp_path):
    write(tmp_path, "pkg/__init__.py", "")
    write(tmp_path, "pkg/a.py", "from ...other import b\n")
    result = analyze_dependencies(tmp_path)
    assert result.graph.invalid_relative_imports == 1
    assert (
        result.imports.resolutions[0].status
        is ImportResolutionStatus.INVALID_RELATIVE
    )
    assert result.circular.cycles == ()


def test_ambiguous_import_only_creates_possible_edge(tmp_path):
    write(tmp_path, "src/duplicate.py", "")
    write(tmp_path, "duplicate.py", "")
    write(tmp_path, "caller.py", "import duplicate\n")
    result = analyze_dependencies(tmp_path)
    assert result.graph.edges == ()
    assert result.graph.possible_edges == (DependencyEdge("caller", "duplicate"),)
    assert result.circular.cycles == ()


def test_explicit_roots_and_no_source_execution(tmp_path):
    write(tmp_path, "src/a.py", "raise RuntimeError('never execute')\nimport b\n")
    write(tmp_path, "src/b.py", "")
    write(tmp_path, "top.py", "import a\n")
    result = analyze_dependencies(
        tmp_path, module_options=ModuleIndexOptions(source_roots=("src",))
    )
    assert result.graph.edges == (DependencyEdge("a", "b"),)
    assert result.module_index.unindexed_files == ("top.py",)
    assert result.imports.statistics.imports_from_unindexed_files == 1


def test_self_import_is_cycle(tmp_path):
    write(tmp_path, "a.py", "import a\n")
    result = analyze_dependencies(tmp_path)
    assert result.circular.cycles == (("a",),)


def test_iterative_scc_handles_deep_chain_and_cycle():
    count = 2500
    nodes = tuple(f"n{i:04d}" for i in range(count))
    edges = tuple(DependencyEdge(nodes[i], nodes[i + 1]) for i in range(count - 1))
    graph = DependencyGraph(
        nodes, edges + (DependencyEdge(nodes[-1], nodes[0]),), (), 0, 0
    )
    result = find_circular_dependencies(graph)
    assert result.components == (nodes,)
    assert result.cycles == (nodes,)


def test_scc_independent_of_edge_order():
    nodes = ("a", "b", "c", "d")
    edges = (
        DependencyEdge("a", "b"),
        DependencyEdge("b", "a"),
        DependencyEdge("c", "d"),
        DependencyEdge("d", "c"),
    )
    first = find_circular_dependencies(DependencyGraph(nodes, edges, (), 0, 0))
    second = find_circular_dependencies(
        DependencyGraph(tuple(reversed(nodes)), tuple(reversed(edges)), (), 0, 0)
    )
    assert first == second
    assert first.cycles == (("a", "b"), ("c", "d"))


def test_ambiguous_importer_edges_are_possible_not_confirmed(tmp_path):
    write(tmp_path, "src/a.py", "import b\n")
    write(tmp_path, "a.py", "import c\n")
    write(tmp_path, "b.py", "")
    write(tmp_path, "c.py", "")
    result = analyze_dependencies(tmp_path)
    assert result.module_index.entry("a").is_ambiguous
    assert result.graph.edges == ()
    assert result.graph.possible_edges == (
        DependencyEdge("a", "b"),
        DependencyEdge("a", "c"),
    )
    assert result.circular.cycles == ()


def test_from_package_member_is_possible_submodule_edge(tmp_path):
    write(tmp_path, "pkg/__init__.py", "sub = object()\n")
    write(tmp_path, "pkg/sub.py", "")
    write(tmp_path, "consumer.py", "from pkg import sub\n")
    result = analyze_dependencies(tmp_path)
    assert DependencyEdge("consumer", "pkg") in result.graph.edges
    assert DependencyEdge("consumer", "pkg.sub") in result.graph.possible_edges
    assert DependencyEdge("consumer", "pkg.sub") not in result.graph.edges
    assert result.imports.resolutions[0].possible_targets == ("pkg.sub",)


def test_direct_submodule_import_remains_confirmed(tmp_path):
    write(tmp_path, "pkg/__init__.py", "")
    write(tmp_path, "pkg/sub.py", "")
    write(tmp_path, "consumer.py", "import pkg.sub\n")
    result = analyze_dependencies(tmp_path)
    assert DependencyEdge("consumer", "pkg.sub") in result.graph.edges
    assert DependencyEdge("consumer", "pkg.sub") not in result.graph.possible_edges


def test_possible_edges_cannot_create_confirmed_cycle(tmp_path):
    write(tmp_path, "pkg/__init__.py", "")
    write(tmp_path, "pkg/sub.py", "import consumer\n")
    write(tmp_path, "consumer.py", "from pkg import sub\n")
    result = analyze_dependencies(tmp_path)
    assert result.circular.cycles == ()
    assert DependencyEdge("consumer", "pkg.sub") in result.graph.possible_edges
