"""Tests for immutable models and JSON projection."""

from __future__ import annotations

import dataclasses
import json

import pytest

from catch.lens.models import (
    SCHEMA_VERSION,
    ClassInfo,
    Diagnostic,
    DiagnosticCategory,
    FunctionInfo,
    ImportInfo,
    RepositoryAnalysis,
    RepositoryStatistics,
    SourceFile,
    SourceKind,
)


def test_schema_version_is_stable():
    assert SCHEMA_VERSION == 1


def test_enum_values_are_strings():
    assert SourceKind.SOURCE.value == "source"
    assert SourceKind.TEST.value == "test"
    assert DiagnosticCategory.SYNTAX_ERROR.value == "syntax-error"
    assert DiagnosticCategory.SKIPPED_SYMLINK.value == "skipped-symlink"


def test_models_are_frozen():
    info = FunctionInfo("f", "f", 1, 1, False)
    with pytest.raises(dataclasses.FrozenInstanceError):
        info.name = "g"


def test_diagnostic_to_dict():
    assert Diagnostic(
        DiagnosticCategory.SYNTAX_ERROR, "invalid syntax", "pkg/mod.py", 4, 9
    ).to_dict() == {
        "category": "syntax-error",
        "message": "invalid syntax",
        "path": "pkg/mod.py",
        "line": 4,
        "column": 9,
    }


@pytest.mark.parametrize(
    ("module", "name", "alias", "level", "expected"),
    [
        ("a.b", None, "c", 0, "a.b"),
        ("", "x", None, 1, ".x"),
        ("pkg", "y", "z", 2, "..pkg.y"),
        ("pkg", "*", None, 0, "pkg.*"),
    ],
)
def test_import_qualified_name(module, name, alias, level, expected):
    assert ImportInfo(module, name, alias, level, 1, 1).qualified_name == expected


def test_import_bound_name():
    assert ImportInfo("a.b", None, "c", 0, 1, 1).bound_name == "c"
    assert ImportInfo("a.b", None, None, 0, 1, 1).bound_name == "a"
    assert ImportInfo("pkg", "y", None, 0, 1, 1).bound_name == "y"


def test_source_file_is_json_serialisable():
    source = SourceFile(
        "pkg/mod.py",
        SourceKind.SOURCE,
        3,
        (FunctionInfo("f", "f", 1, 2, True),),
        (ClassInfo("C", "C", 3, 3),),
        (ImportInfo("os", None, None, 0, 1, 1),),
    )
    payload = source.to_dict()
    assert payload["kind"] == "source"
    assert payload["functions"][0]["is_async"] is True
    json.dumps(payload)


def test_repository_analysis_to_dict_schema():
    analysis = RepositoryAnalysis(
        ".", (), (), (), RepositoryStatistics(0, 0, 0, 0, 0, 0, 0, 0, 0)
    )
    payload = analysis.to_dict()
    assert set(payload) == {
        "schema_version",
        "root",
        "statistics",
        "files",
        "skipped_paths",
        "diagnostics",
    }
    assert payload["root"] == "."
    assert payload["schema_version"] == SCHEMA_VERSION
    assert payload["statistics"]["files_total"] == 0
    assert analysis.has_diagnostics is False


@pytest.mark.parametrize("file_level", [True, False])
def test_diagnostics_at_either_level_are_detected(file_level: bool) -> None:
    diagnostic = Diagnostic(DiagnosticCategory.UNREADABLE, "cannot read", "a.py")
    source = SourceFile(
        "a.py", SourceKind.SOURCE, 0, diagnostics=(diagnostic,) if file_level else ()
    )
    analysis = RepositoryAnalysis(
        ".",
        (source,),
        (),
        () if file_level else (diagnostic,),
        RepositoryStatistics(1, 1, 0, 0, 0, 0, 0, 1, 0),
    )
    assert analysis.has_diagnostics
    payload = analysis.to_dict()
    assert payload["statistics"]["diagnostics_total"] == 1
    diagnostics = (
        payload["files"][0]["diagnostics"] if file_level else payload["diagnostics"]
    )
    assert diagnostics == [diagnostic.to_dict()]


def test_json_projection_does_not_mutate_model() -> None:
    function = FunctionInfo("f", "C.f", 2, 3, False)
    cls = ClassInfo("C", "C", 1, 3, (function,))
    source = SourceFile("a.py", SourceKind.SOURCE, 3, (function,), (cls,))
    payload = source.to_dict()
    payload["classes"][0]["methods"][0]["name"] = "changed"
    payload["functions"].clear()
    assert source.classes[0].methods[0].name == "f"
    assert source.functions == (function,)
    assert source.to_dict()["classes"][0]["methods"][0]["name"] == "f"


def test_full_repository_payload_round_trips() -> None:
    function = FunctionInfo("f", "f", 2, 3, True)
    source = SourceFile(
        "café.py",
        SourceKind.TEST,
        3,
        (function,),
        (),
        (ImportInfo("pkg", "x", "y", 1, 1, 1),),
    )
    analysis = RepositoryAnalysis(
        ".", (source,), (), (), RepositoryStatistics(1, 0, 1, 3, 1, 0, 1, 0, 0)
    )
    payload = analysis.to_dict()
    assert json.loads(json.dumps(payload, sort_keys=True)) == payload
    assert payload["files"][0]["imports"][0]["qualified_name"] == ".pkg.x"
    assert payload["files"][0]["imports"][0]["bound_name"] == "y"
