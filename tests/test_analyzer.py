"""Tests for the public analyze_repository API."""

from __future__ import annotations

import json

import pytest

from catch.errors import InvalidPathReason, InvalidRepositoryError
from catch.lens import analyze_repository, classify_path
from catch.lens.models import DiagnosticCategory, SourceKind
from conftest import write
from test_discovery import make_symlink


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("pkg/mod.py", SourceKind.SOURCE),
        ("mod.py", SourceKind.SOURCE),
        ("tests/test_mod.py", SourceKind.TEST),
        ("tests/helper.py", SourceKind.TEST),
        ("pkg/testing/util.py", SourceKind.TEST),
        ("pkg/test/thing.py", SourceKind.TEST),
        ("conftest.py", SourceKind.TEST),
        ("pkg/conftest.py", SourceKind.TEST),
        ("test_api.py", SourceKind.TEST),
        ("api_test.py", SourceKind.TEST),
        ("testing.py", SourceKind.SOURCE),
        ("mytest.py", SourceKind.SOURCE),
    ],
)
def test_classify_path(path, expected):
    assert classify_path(path) is expected


def test_valid_repository(tmp_path):
    write(tmp_path, "pkg/__init__.py", "")
    write(
        tmp_path,
        "pkg/core.py",
        "import os\n\nclass Engine:\n    def run(self):\n        return os.getcwd()\n",
    )
    write(tmp_path, "tests/test_core.py", "def test_engine():\n    pass\n")
    analysis = analyze_repository(tmp_path)
    stats = analysis.statistics
    assert analysis.root == "."
    assert [item.path for item in analysis.files] == [
        "pkg/__init__.py",
        "pkg/core.py",
        "tests/test_core.py",
    ]
    assert (stats.files_total, stats.files_source, stats.files_test) == (3, 2, 1)
    assert (
        stats.functions_total,
        stats.classes_total,
        stats.imports_total,
        stats.diagnostics_total,
    ) == (2, 1, 1, 0)
    assert analysis.has_diagnostics is False


def test_empty_repository_is_valid(tmp_path):
    analysis = analyze_repository(tmp_path)
    assert analysis.files == ()
    assert analysis.statistics.files_total == 0
    assert analysis.has_diagnostics is False
    assert analysis.to_dict()["files"] == []


def test_nonexistent_path_raises_typed_error(tmp_path):
    with pytest.raises(InvalidRepositoryError) as excinfo:
        analyze_repository(tmp_path / "missing")
    assert excinfo.value.reason is InvalidPathReason.NOT_FOUND


def test_file_path_raises_not_a_directory(tmp_path):
    with pytest.raises(InvalidRepositoryError) as excinfo:
        analyze_repository(write(tmp_path, "single.py", ""))
    assert excinfo.value.reason is InvalidPathReason.NOT_A_DIRECTORY


def test_invalid_syntax_yields_partial_results(tmp_path):
    write(tmp_path, "good.py", "def ok():\n    pass\n")
    write(tmp_path, "bad.py", "def broken(:\n")
    analysis = analyze_repository(tmp_path)
    assert [item.path for item in analysis.files] == ["bad.py", "good.py"]
    bad, good = analysis.files
    assert bad.diagnostics[0].category is DiagnosticCategory.SYNTAX_ERROR
    assert bad.diagnostics[0].line == 1
    assert good.diagnostics == ()
    assert good.functions[0].name == "ok"
    assert analysis.statistics.diagnostics_total == 1
    assert analysis.has_diagnostics is True


def test_json_is_deterministic(tmp_path):
    write(tmp_path, "b.py", "import sys\n\ndef f(x):\n    return x\n")
    write(tmp_path, "a.py", "class A:\n    async def m(self):\n        pass\n")
    assert json.dumps(
        analyze_repository(tmp_path).to_dict(), sort_keys=True
    ) == json.dumps(analyze_repository(tmp_path).to_dict(), sort_keys=True)


def test_json_contains_no_absolute_paths(tmp_path):
    write(tmp_path, "pkg/mod.py", "x = 1\n")
    payload = json.dumps(analyze_repository(tmp_path).to_dict())
    assert str(tmp_path) not in payload
    assert "pkg/mod.py" in payload


def test_skipped_symlinks_are_reported_in_analysis(tmp_path):
    write(tmp_path, "real.py", "x = 1\n")
    make_symlink(tmp_path / "link.py", tmp_path / "real.py")
    analysis = analyze_repository(tmp_path)
    assert [item.path for item in analysis.files] == ["real.py"]
    assert analysis.skipped_paths == ("link.py",)
    assert analysis.statistics.skipped_paths_total == 1
    assert analysis.diagnostics[0].category is DiagnosticCategory.SKIPPED_SYMLINK
    assert analysis.has_diagnostics is True


def test_definitions_are_sorted_by_line(tmp_path):
    write(
        tmp_path,
        "order.py",
        "def zebra():\n    pass\n\nclass Apple:\n    pass\n\ndef alpha():\n    pass\n",
    )
    result = analyze_repository(tmp_path).files[0]
    assert [item.name for item in result.functions] == ["zebra", "alpha"]
    assert [item.name for item in result.classes] == ["Apple"]


def test_same_tree_different_roots(tmp_path):
    for folder in ("one", "two"):
        write(tmp_path / folder, "broken.py", "def broken(:\n")
    assert (
        analyze_repository(tmp_path / "one").to_dict()
        == analyze_repository(tmp_path / "two").to_dict()
    )


def test_analysis_respects_size_option(tmp_path):
    from catch.lens import DiscoveryOptions

    write(tmp_path, "a.py", "x = 1\n")
    result = analyze_repository(tmp_path, options=DiscoveryOptions(max_file_bytes=2))
    assert result.files[0].diagnostics[0].category is DiagnosticCategory.TOO_LARGE
    assert result.statistics.files_total == 1
    assert result.statistics.diagnostics_total == 1


def test_analysis_does_not_execute_repository(tmp_path):
    marker = tmp_path / "executed"
    write(
        tmp_path,
        "dangerous.py",
        f"from pathlib import Path\nPath({str(marker)!r}).touch()\nraise SystemExit(1)\n",
    )
    result = analyze_repository(tmp_path)
    assert result.statistics.files_total == 1
    assert result.statistics.diagnostics_total == 0
    assert not marker.exists()


def test_public_package_export():
    from catch import analyze_repository as public

    assert public is analyze_repository
