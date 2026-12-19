"""Conservative import resolution and module index regression tests."""

from __future__ import annotations

from catch.lens.imports import (
    ImportResolutionReason,
    ImportResolutionStatus,
    resolve_import,
)
from catch.lens.models import ImportInfo, SourceFile, SourceKind
from catch.lens.modules import ModuleFileKind, ModuleIndexOptions, build_module_index


def source(path: str) -> SourceFile:
    return SourceFile(path, SourceKind.SOURCE, 1)


def resolve(index, importer, kind, module, name=None, level=0):
    return resolve_import(
        ImportInfo(module, name, None, level, 1, 1),
        path="pkg/a.py",
        importer=importer,
        importer_kind=kind,
        index=index,
    )


def test_module_index_source_root_precedence_and_ambiguity():
    index = build_module_index([source("pkg/a.py"), source("src/pkg/a.py")])
    entry = index.entry("pkg.a")
    assert entry is not None
    assert entry.is_ambiguous
    assert [candidate.source_root for candidate in entry.candidates] == ["src", "."]
    assert index.statistics.ambiguous_modules_total == 1


def test_relative_import_resolution_and_invalid_escape():
    index = build_module_index(
        [source("pkg/__init__.py"), source("pkg/a.py"), source("pkg/b.py")]
    )
    result = resolve(index, "pkg.a", ModuleFileKind.MODULE, "", "b", 1)
    assert result.status is ImportResolutionStatus.RESOLVED
    assert result.targets == ("pkg", "pkg.b")
    invalid = resolve(index, "pkg.a", ModuleFileKind.MODULE, "x", level=3)
    assert invalid.status is ImportResolutionStatus.INVALID_RELATIVE
    assert invalid.targets == ()


def test_ambiguous_imports_are_not_silently_resolved():
    index = build_module_index([source("src/x.py"), source("x.py"), source("a.py")])
    result = resolve(index, "a", ModuleFileKind.MODULE, "x")
    assert result.status is ImportResolutionStatus.AMBIGUOUS
    assert result.reason is ImportResolutionReason.AMBIGUOUS_CANDIDATES
    assert result.ambiguous_targets == ("x",)


def test_external_import_is_unresolved_not_executed():
    index = build_module_index([source("a.py")])
    result = resolve(index, "a", ModuleFileKind.MODULE, "os")
    assert result.status is ImportResolutionStatus.UNRESOLVED
    assert result.reason is ImportResolutionReason.NOT_IN_MODULE_INDEX


def test_explicit_source_root_avoids_implicit_root():
    index = build_module_index(
        [source("src/x.py"), source("x.py")],
        ModuleIndexOptions(source_roots=("src",)),
    )
    assert index.entry("x") is not None
    assert not index.entry("x").is_ambiguous
    assert index.unindexed_files == ("x.py",)


def test_from_package_member_is_marked_as_possible_submodule():
    index = build_module_index(
        [source("pkg/__init__.py"), source("pkg/sub.py"), source("consumer.py")]
    )
    result = resolve(index, "consumer", ModuleFileKind.MODULE, "pkg", "sub")
    assert result.status is ImportResolutionStatus.RESOLVED
    assert result.targets == ("pkg", "pkg.sub")
    assert result.possible_targets == ("pkg.sub",)
    assert result.to_dict()["possible_targets"] == ["pkg.sub"]
