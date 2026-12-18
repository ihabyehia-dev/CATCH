"""Tests for encoding, AST facts and bounded reads."""

from __future__ import annotations

import os

import pytest

from catch.lens import parser
from catch.lens.models import DiagnosticCategory
from catch.lens.parser import parse_file, parse_source

MAX_BYTES = 2 * 1024 * 1024


def test_empty_file():
    result = parse_source("", display_path="empty.py")
    assert result.line_count == 0
    assert (
        result.functions == result.classes == result.imports == result.diagnostics == ()
    )


def test_line_count_and_crlf(tmp_path):
    path = tmp_path / "crlf.py"
    path.write_bytes(b"x = 1\r\ny = 2\r\n")
    result = parse_file(path, "crlf.py", MAX_BYTES)
    assert result.line_count == 2
    assert result.diagnostics == ()


def test_bom_is_stripped(tmp_path):
    path = tmp_path / "bom.py"
    path.write_bytes(b"\xef\xbb\xbff = 1\n")
    result = parse_file(path, "bom.py", MAX_BYTES)
    assert result.line_count == 1
    assert result.diagnostics == result.functions == ()


def test_latin1_coding_cookie(tmp_path):
    path = tmp_path / "latin.py"
    path.write_bytes(b"# -*- coding: latin-1 -*-\nname = 'caf\xe9'\n")
    result = parse_file(path, "latin.py", MAX_BYTES)
    assert result.line_count == 2
    assert result.diagnostics == ()


def test_undecodable_file_reports_diagnostic(tmp_path):
    path = tmp_path / "bad.py"
    path.write_bytes(b"x = '\xff\xfe'\n")
    result = parse_file(path, "bad.py", MAX_BYTES)
    assert len(result.diagnostics) == 1
    assert result.diagnostics[0].category is DiagnosticCategory.UNDECODABLE


def test_null_bytes_do_not_crash(tmp_path):
    path = tmp_path / "null.py"
    path.write_bytes(b"x = 1\x00\n")
    result = parse_file(path, "null.py", MAX_BYTES)
    assert len(result.diagnostics) == 1
    assert result.diagnostics[0].category is DiagnosticCategory.SYNTAX_ERROR


def test_syntax_error_carries_line_and_column():
    result = parse_source("def broken(:\n    pass\n", display_path="broken.py")
    assert result.line_count == 2
    assert result.functions == ()
    assert len(result.diagnostics) == 1
    diagnostic = result.diagnostics[0]
    assert diagnostic.category is DiagnosticCategory.SYNTAX_ERROR
    assert diagnostic.line == 1
    assert diagnostic.column is not None


def test_unreadable_file_reports_diagnostic(tmp_path, monkeypatch):
    path = tmp_path / "locked.py"
    path.write_text("x = 1\n", encoding="utf-8")

    def boom(*args, **kwargs):
        raise PermissionError(13, "Permission denied", str(path))

    monkeypatch.setattr(parser.os, "open", boom)
    result = parse_file(path, "locked.py", MAX_BYTES)
    assert len(result.diagnostics) == 1
    assert result.diagnostics[0].category is DiagnosticCategory.UNREADABLE
    assert str(tmp_path) not in result.diagnostics[0].message


def test_size_cap(tmp_path):
    path = tmp_path / "big.py"
    path.write_text("x = 1\n" * 100, encoding="utf-8")
    result = parse_file(path, "big.py", 10)
    assert result.line_count == 0
    assert result.diagnostics[0].category is DiagnosticCategory.TOO_LARGE


def test_recursion_error_is_caught(monkeypatch):
    def raise_recursion(*args, **kwargs):
        raise RecursionError("too deep")

    monkeypatch.setattr(parser.ast, "parse", raise_recursion)
    result = parse_source("x = 1\n", display_path="deep.py")
    assert result.diagnostics[0].category is DiagnosticCategory.RECURSION_ERROR


def test_sync_and_async_functions():
    result = parse_source(
        "def sync_f():\n    pass\n\nasync def async_f():\n    pass\n",
        display_path="funcs.py",
    )
    assert [(item.name, item.is_async) for item in result.functions] == [
        ("sync_f", False),
        ("async_f", True),
    ]


def test_classes_methods_and_nesting():
    source = (
        "class Outer:\n    class Inner:\n        def deep(self):\n            pass\n"
        "\n    async def handler(self):\n        def nested():\n            pass\n        return nested\n"
    )
    result = parse_source(source, display_path="classes.py")
    assert [item.qualified_name for item in result.functions] == [
        "Outer.Inner.deep",
        "Outer.handler",
        "Outer.handler.nested",
    ]
    assert [item.qualified_name for item in result.classes] == ["Outer", "Outer.Inner"]
    assert [method.name for method in result.classes[0].methods] == ["handler"]
    assert result.classes[0].methods[0].is_async is True


def test_imports_all_forms_with_line_numbers():
    source = "import os\nimport a.b as c\nfrom . import x\nfrom ..pkg import y as z\nfrom pkg import *\n"
    result = parse_source(source, display_path="imports.py")
    assert [
        (item.module, item.name, item.alias, item.level, item.line)
        for item in result.imports
    ] == [
        ("os", None, None, 0, 1),
        ("a.b", None, "c", 0, 2),
        ("", "x", None, 1, 3),
        ("pkg", "y", "z", 2, 4),
        ("pkg", "*", None, 0, 5),
    ]


def test_multiple_aliases_on_one_import_line():
    result = parse_source("import os, sys as system\n", display_path="multi.py")
    assert [(item.module, item.alias, item.line) for item in result.imports] == [
        ("os", None, 1),
        ("sys", "system", 1),
    ]


def test_analyzed_code_is_never_executed(tmp_path):
    marker = tmp_path / "EXECUTED"
    source = f"from pathlib import Path\nPath({str(marker)!r}).write_text('executed', encoding='utf-8')\nraise SystemExit('must not run')\n"
    path = tmp_path / "dangerous.py"
    path.write_text(source, encoding="utf-8")
    result = parse_file(path, "dangerous.py", MAX_BYTES)
    assert result.diagnostics == ()
    assert result.imports[0].module == "pathlib"
    assert not marker.exists()


# Additional security and robustness regression tests.
@pytest.mark.parametrize("cookie", ["does-not-exist", "base64", "hex", "utf-8-sig"])
def test_unsupported_or_valid_encoding_cookie(cookie):
    raw = f"# coding: {cookie}\nx = 1\n".encode()
    text, diagnostic = parser.decode_source(raw)
    if cookie == "utf-8-sig":
        assert text is not None
        assert diagnostic is None
    else:
        assert text is None
        assert diagnostic.category is DiagnosticCategory.UNDECODABLE


def test_growth_after_stat_cannot_bypass_cap(tmp_path, monkeypatch):
    path = tmp_path / "growing.py"
    path.write_bytes(b"x=1\n")
    original_open = os.open

    def grow(file, flags, *args, **kwargs):
        path.write_bytes(b"x=1\n" * 100)
        return original_open(file, flags, *args, **kwargs)

    monkeypatch.setattr(parser.os, "open", grow)
    result = parse_file(path, "growing.py", 8)
    assert result.diagnostics[0].category is DiagnosticCategory.TOO_LARGE


def test_deep_expression_does_not_overflow_walker():
    result = parse_source("x=" + "+".join(["1"] * 1500) + "\n", display_path="deep.py")
    assert (
        not result.diagnostics
        or result.diagnostics[0].category is DiagnosticCategory.RECURSION_ERROR
    )


def test_exact_size_boundary(tmp_path):
    path = tmp_path / "exact.py"
    path.write_bytes(b"x=1\n")
    assert parse_file(path, "exact.py", 4).diagnostics == ()
    assert (
        parse_file(path, "exact.py", 3).diagnostics[0].category
        is DiagnosticCategory.TOO_LARGE
    )


def test_parse_rejects_symlink_even_when_discovery_bypassed(tmp_path):
    target = tmp_path / "target.py"
    target.write_text("x = 1", encoding="utf-8")
    link = tmp_path / "link.py"
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    assert (
        parse_file(link, "link.py", MAX_BYTES).diagnostics[0].category
        is DiagnosticCategory.SKIPPED_SYMLINK
    )


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="POSIX FIFO required")
def test_special_file_is_rejected(tmp_path):
    path = tmp_path / "fifo.py"
    os.mkfifo(path)
    assert (
        parse_file(path, "fifo.py", MAX_BYTES).diagnostics[0].category
        is DiagnosticCategory.UNREADABLE
    )


def test_root_containment_rejects_outside_regular_file(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    outside = tmp_path / "outside.py"
    outside.write_text("def private(): pass\n", encoding="utf-8")
    result = parse_file(outside.resolve(), "outside.py", MAX_BYTES, root=root.resolve())
    assert result.diagnostics[0].category is DiagnosticCategory.SKIPPED_SYMLINK
    assert result.functions == ()


def test_root_containment_accepts_nested_regular_file(tmp_path):
    root = tmp_path.resolve()
    path = root / "pkg" / "mod.py"
    path.parent.mkdir()
    path.write_text("def actual(): pass\n", encoding="utf-8")
    result = parse_file(path, "pkg/mod.py", MAX_BYTES, root=root)
    assert result.diagnostics == ()
    assert result.functions[0].name == "actual"


def test_parser_rejects_linked_parent(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "hidden.py").write_text("x = 1\n", encoding="utf-8")
    root = tmp_path / "repo"
    root.mkdir()
    link = root / "link"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("directory symlinks unavailable")
    result = parse_file(
        root.resolve() / "link" / "hidden.py",
        "link/hidden.py",
        MAX_BYTES,
        root=root.resolve(),
    )
    assert result.diagnostics[0].category is DiagnosticCategory.SKIPPED_SYMLINK


def test_negative_size_limit_rejected(tmp_path):
    with pytest.raises(ValueError, match="must not be negative"):
        parse_file(tmp_path / "any.py", "any.py", -1)


def test_multiline_definition_spans_and_nested_imports():
    result = parse_source(
        "def outer(\n    x,\n):\n    import os\n    return x\n",
        display_path="span.py",
    )
    assert result.diagnostics == ()
    assert (result.functions[0].line, result.functions[0].end_line) == (1, 5)
    assert result.imports[0].module == "os"
    assert result.imports[0].line == 4
