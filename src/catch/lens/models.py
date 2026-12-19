"""Typed, immutable data model for CATCH Lens repository analysis."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

SCHEMA_VERSION = 1


class SourceKind(StrEnum):
    SOURCE = "source"
    TEST = "test"


class DiagnosticCategory(StrEnum):
    UNREADABLE = "unreadable"
    UNDECODABLE = "undecodable"
    SYNTAX_ERROR = "syntax-error"
    RECURSION_ERROR = "recursion-error"
    TOO_LARGE = "too-large"
    SKIPPED_SYMLINK = "skipped-symlink"
    UNREADABLE_DIRECTORY = "unreadable-directory"
    RESOURCE_LIMIT = "resource-limit"
    INVALID_SOURCE_ROOT = "invalid-source-root"
    DUPLICATE_SOURCE_ROOT = "duplicate-source-root"
    DUPLICATE_INPUT = "duplicate-input"
    INVALID_SOURCE_PATH = "invalid-source-path"
    UNSUPPORTED_SOURCE_LAYOUT = "unsupported-source-layout"
    INVALID_MODULE_NAME = "invalid-module-name"
    UNSAFE_MODULE_PATH = "unsafe-module-path"
    AMBIGUOUS_MODULE = "ambiguous-module"
    PACKAGE_MODULE_CONFLICT = "package-module-conflict"
    INVALID_RELATIVE_IMPORT = "invalid-relative-import"


@dataclass(frozen=True)
class Diagnostic:
    category: DiagnosticCategory
    message: str
    path: str | None = None
    line: int | None = None
    column: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "category": self.category.value,
            "message": self.message,
            "path": self.path,
            "line": self.line,
            "column": self.column,
        }


@dataclass(frozen=True)
class ImportInfo:
    """One imported name; level counts leading relative-import dots."""

    module: str
    name: str | None
    alias: str | None
    level: int
    line: int
    end_line: int

    @property
    def qualified_name(self) -> str:
        prefix = "." * self.level
        if self.name is None:
            return f"{prefix}{self.module}"
        if not self.module:
            return f"{prefix}{self.name}"
        return f"{prefix}{self.module}.{self.name}"

    @property
    def bound_name(self) -> str:
        if self.alias is not None:
            return self.alias
        if self.name is not None:
            return self.name
        return self.module.split(".", 1)[0]

    def to_dict(self) -> dict[str, Any]:
        return {
            "module": self.module,
            "name": self.name,
            "alias": self.alias,
            "level": self.level,
            "line": self.line,
            "end_line": self.end_line,
            "qualified_name": self.qualified_name,
            "bound_name": self.bound_name,
        }


@dataclass(frozen=True)
class FunctionInfo:
    name: str
    qualified_name: str
    line: int
    end_line: int
    is_async: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "qualified_name": self.qualified_name,
            "line": self.line,
            "end_line": self.end_line,
            "is_async": self.is_async,
        }


@dataclass(frozen=True)
class ClassInfo:
    name: str
    qualified_name: str
    line: int
    end_line: int
    methods: tuple[FunctionInfo, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "qualified_name": self.qualified_name,
            "line": self.line,
            "end_line": self.end_line,
            "methods": [method.to_dict() for method in self.methods],
        }


@dataclass(frozen=True)
class SourceFile:
    path: str
    kind: SourceKind
    line_count: int
    functions: tuple[FunctionInfo, ...] = ()
    classes: tuple[ClassInfo, ...] = ()
    imports: tuple[ImportInfo, ...] = ()
    diagnostics: tuple[Diagnostic, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "kind": self.kind.value,
            "line_count": self.line_count,
            "functions": [item.to_dict() for item in self.functions],
            "classes": [item.to_dict() for item in self.classes],
            "imports": [item.to_dict() for item in self.imports],
            "diagnostics": [item.to_dict() for item in self.diagnostics],
        }


@dataclass(frozen=True)
class RepositoryStatistics:
    files_total: int
    files_source: int
    files_test: int
    lines_total: int
    functions_total: int
    classes_total: int
    imports_total: int
    diagnostics_total: int
    skipped_paths_total: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "files_total": self.files_total,
            "files_source": self.files_source,
            "files_test": self.files_test,
            "lines_total": self.lines_total,
            "functions_total": self.functions_total,
            "classes_total": self.classes_total,
            "imports_total": self.imports_total,
            "diagnostics_total": self.diagnostics_total,
            "skipped_paths_total": self.skipped_paths_total,
        }


@dataclass(frozen=True)
class RepositoryAnalysis:
    root: str
    files: tuple[SourceFile, ...]
    skipped_paths: tuple[str, ...]
    diagnostics: tuple[Diagnostic, ...]
    statistics: RepositoryStatistics

    @property
    def has_diagnostics(self) -> bool:
        return bool(self.diagnostics) or any(f.diagnostics for f in self.files)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "root": self.root,
            "statistics": self.statistics.to_dict(),
            "files": [item.to_dict() for item in self.files],
            "skipped_paths": list(self.skipped_paths),
            "diagnostics": [item.to_dict() for item in self.diagnostics],
        }
