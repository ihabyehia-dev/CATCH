"""Lens result models and deterministic repository discovery."""

from catch.lens.discovery import (
    DEFAULT_IGNORED_DIRECTORIES,
    DEFAULT_MAX_FILE_BYTES,
    DiscoveryOptions,
    DiscoveryResult,
    discover_python_files,
    validate_root,
)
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

__all__ = [
    "DEFAULT_IGNORED_DIRECTORIES",
    "DEFAULT_MAX_FILE_BYTES",
    "SCHEMA_VERSION",
    "ClassInfo",
    "Diagnostic",
    "DiagnosticCategory",
    "DiscoveryOptions",
    "DiscoveryResult",
    "FunctionInfo",
    "ImportInfo",
    "RepositoryAnalysis",
    "RepositoryStatistics",
    "SourceFile",
    "SourceKind",
    "discover_python_files",
    "validate_root",
]
