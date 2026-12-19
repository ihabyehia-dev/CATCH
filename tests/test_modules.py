"""Module index edge cases and deterministic behavior regression tests."""

from __future__ import annotations

import json

from catch.lens.models import SourceFile, SourceKind
from catch.lens.modules import ModuleIndexOptions, build_module_index


def source(path: str) -> SourceFile:
    return SourceFile(path, SourceKind.SOURCE, 1)


def test_index_independent_of_input_order():
    files = [source("src/pkg/__init__.py"), source("src/pkg/a.py"), source("a.py")]
    first = build_module_index(files)
    second = build_module_index(reversed(files))
    assert first.to_dict() == second.to_dict()
    assert json.loads(json.dumps(first.to_dict())) == first.to_dict()


def test_empty_explicit_roots_index_nothing():
    result = build_module_index([source("a.py")], ModuleIndexOptions(()))
    assert result.modules == ()
    assert result.unindexed_files == ("a.py",)


def test_invalid_source_root_is_diagnostic():
    result = build_module_index(
        [source("a.py")], ModuleIndexOptions(("../escape", "."))
    )
    assert any(d.category.value == "invalid-source-root" for d in result.diagnostics)
    assert result.entry("a") is not None


def test_duplicate_source_file_not_double_counted():
    result = build_module_index([source("a.py"), source("a.py")])
    assert result.statistics.duplicate_inputs_total == 1
    assert result.statistics.files_total == 1


def test_package_module_conflict_detected():
    result = build_module_index([source("pkg.py"), source("pkg/__init__.py")])
    entry = result.entry("pkg")
    assert entry is not None
    assert entry.has_package_module_conflict
    assert entry.is_ambiguous


def test_namespace_ancestor_importability():
    result = build_module_index([source("alpha/beta/leaf.py")])
    assert result.is_importable("alpha")
    assert result.is_importable("alpha.beta")
    assert result.is_importable("alpha.beta.leaf")


def test_non_package_module_blocks_nested_import():
    result = build_module_index([source("alpha.py"), source("alpha/beta.py")])
    assert result.is_importable("alpha")
    assert not result.is_importable("alpha.beta")


def test_invalid_module_names_remain_unindexed():
    result = build_module_index([source("not-valid.py"), source("valid.py")])
    assert result.entry("valid") is not None
    assert "not-valid.py" in result.unindexed_files


def test_explicit_nested_source_root_owns_file():
    result = build_module_index(
        [source("src/vendor/a.py")],
        ModuleIndexOptions(("src", "src/vendor")),
    )
    entry = result.entry("a")
    assert entry is not None
    assert entry.candidates[0].source_root == "src/vendor"
    assert result.entry("vendor.a") is None
