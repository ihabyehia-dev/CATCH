"""Read bounded Python source and extract syntax facts without execution."""

from __future__ import annotations

import ast
import io
import os
import stat
import tokenize
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from catch.lens.control_flow import ControlFlowAnalysis, analyze_control_flow
from catch.lens.discovery import is_link
from catch.lens.models import (
    ClassInfo,
    Diagnostic,
    DiagnosticCategory,
    FunctionInfo,
    ImportInfo,
)


if TYPE_CHECKING:
    from catch.lens.cache import AnalysisCache


@dataclass(frozen=True)
class ParsedFile:
    line_count: int
    functions: tuple[FunctionInfo, ...]
    classes: tuple[ClassInfo, ...]
    imports: tuple[ImportInfo, ...]
    diagnostics: tuple[Diagnostic, ...]
    control_flow: ControlFlowAnalysis | None = None


def count_lines(text: str) -> int:
    return len(text.splitlines())


def decode_source(raw: bytes) -> tuple[str | None, Diagnostic | None]:
    try:
        encoding, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
        return raw.decode(encoding), None
    except (SyntaxError, LookupError, UnicodeError, ValueError):
        return None, Diagnostic(
            DiagnosticCategory.UNDECODABLE, "source encoding is invalid or unsupported"
        )


def _failure(
    display_path: str,
    category: DiagnosticCategory,
    message: str,
    *,
    line_count: int = 0,
    line: int | None = None,
    column: int | None = None,
) -> ParsedFile:
    return ParsedFile(
        line_count,
        (),
        (),
        (),
        (Diagnostic(category, message, display_path, line, column),),
    )


def parse_file(
    path: Path,
    display_path: str,
    max_file_bytes: int,
    *,
    root: Path | None = None,
    cache: AnalysisCache | None = None,
) -> ParsedFile:
    """Bound actual reads; reject links, non-regular files and changed paths.

    This is not a filesystem sandbox against an actively mutating checkout.
    """
    if max_file_bytes < 0:
        raise ValueError("max_file_bytes must not be negative")
    try:
        info = path.lstat()
        if is_link(info) or (root is not None and path.resolve(strict=True) != path):
            return _failure(
                display_path,
                DiagnosticCategory.SKIPPED_SYMLINK,
                "source path changed or is a link; not followed",
            )
        if root is not None and not path.is_relative_to(root):
            return _failure(
                display_path,
                DiagnosticCategory.SKIPPED_SYMLINK,
                "source path escapes repository root",
            )
        if not stat.S_ISREG(info.st_mode):
            return _failure(
                display_path,
                DiagnosticCategory.UNREADABLE,
                "source is not a regular file",
            )
        if info.st_size > max_file_bytes:
            return _failure(
                display_path,
                DiagnosticCategory.TOO_LARGE,
                f"file exceeds the {max_file_bytes} byte limit",
            )
        flags = (
            os.O_RDONLY
            | getattr(os, "O_BINARY", 0)
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_NONBLOCK", 0)
        )
        fd = os.open(path, flags)
        try:
            opened = os.fstat(fd)
            if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(info, opened):
                return _failure(
                    display_path,
                    DiagnosticCategory.UNREADABLE,
                    "source changed before opening",
                )
            with os.fdopen(fd, "rb", closefd=False) as stream:
                raw = stream.read(max_file_bytes + 1)
        finally:
            os.close(fd)
    except (OSError, RuntimeError, ValueError):
        return _failure(
            display_path, DiagnosticCategory.UNREADABLE, "source could not be read"
        )
    if len(raw) > max_file_bytes:
        return _failure(
            display_path,
            DiagnosticCategory.TOO_LARGE,
            f"file exceeds the {max_file_bytes} byte limit",
        )
    if cache is not None:
        cached = cache.get(raw, display_path)
        if cached is not None:
            return cached
    text, decode_error = decode_source(raw)
    if text is None:
        assert decode_error is not None
        return _failure(display_path, decode_error.category, decode_error.message)
    parsed = parse_source(text, display_path=display_path)
    if cache is not None:
        cache.put(raw, display_path, parsed)
    return parsed


def _function(
    node: ast.FunctionDef | ast.AsyncFunctionDef, prefix: str
) -> FunctionInfo:
    return FunctionInfo(
        node.name,
        prefix + node.name,
        node.lineno,
        node.end_lineno or node.lineno,
        isinstance(node, ast.AsyncFunctionDef),
    )


def parse_source(text: str, *, display_path: str) -> ParsedFile:
    line_count = count_lines(text)
    try:
        tree = ast.parse(text, filename=display_path, mode="exec")
        functions, classes = _collect_definitions(tree)
        imports = _collect_imports(tree)
    except SyntaxError as exc:
        # Do not echo source tokens or arbitrary parser text in diagnostics.
        return _failure(
            display_path,
            DiagnosticCategory.SYNTAX_ERROR,
            "invalid Python syntax",
            line_count=line_count,
            line=exc.lineno,
            column=exc.offset,
        )
    except RecursionError:
        return _failure(
            display_path,
            DiagnosticCategory.RECURSION_ERROR,
            "source nesting exceeds the parser recursion limit",
            line_count=line_count,
        )
    except (ValueError, UnicodeError):
        return _failure(
            display_path,
            DiagnosticCategory.SYNTAX_ERROR,
            "source cannot be parsed",
            line_count=line_count,
        )
    return ParsedFile(
        line_count,
        functions,
        classes,
        imports,
        (),
        analyze_control_flow(text),
    )


def _collect_definitions(
    tree: ast.AST,
) -> tuple[tuple[FunctionInfo, ...], tuple[ClassInfo, ...]]:
    functions: list[FunctionInfo] = []
    classes: list[ClassInfo] = []
    # An explicit stack avoids a second recursion limit on valid deep ASTs.
    stack = [(tree, "")]
    while stack:
        node, prefix = stack.pop()
        child_prefix = prefix
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            info = _function(node, prefix)
            functions.append(info)
            child_prefix = info.qualified_name + "."
        elif isinstance(node, ast.ClassDef):
            name = prefix + node.name
            methods = tuple(
                sorted(
                    (
                        _function(item, name + ".")
                        for item in node.body
                        if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef)
                    ),
                    key=lambda item: (item.line, item.name),
                )
            )
            classes.append(
                ClassInfo(
                    node.name,
                    name,
                    node.lineno,
                    node.end_lineno or node.lineno,
                    methods,
                )
            )
            child_prefix = name + "."
        stack.extend((child, child_prefix) for child in ast.iter_child_nodes(node))
    return (
        tuple(
            sorted(
                functions, key=lambda item: (item.line, item.name, item.qualified_name)
            )
        ),
        tuple(
            sorted(
                classes, key=lambda item: (item.line, item.name, item.qualified_name)
            )
        ),
    )


def _collect_imports(tree: ast.AST) -> tuple[ImportInfo, ...]:
    imports: list[ImportInfo] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(
                    ImportInfo(
                        alias.name,
                        None,
                        alias.asname,
                        0,
                        node.lineno,
                        node.end_lineno or node.lineno,
                    )
                )
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                imports.append(
                    ImportInfo(
                        node.module or "",
                        alias.name,
                        alias.asname,
                        node.level,
                        node.lineno,
                        node.end_lineno or node.lineno,
                    )
                )
    return tuple(
        sorted(
            imports, key=lambda item: (item.line, item.qualified_name, item.alias or "")
        )
    )
