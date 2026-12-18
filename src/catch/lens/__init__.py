"""Lens result models, repository discovery and Python parsing."""

from catch.lens.analyzer import TEST_DIRECTORY_NAMES, analyze_repository, classify_path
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
from catch.lens.parser import ParsedFile, parse_file, parse_source

__all__ = [
    "DEFAULT_IGNORED_DIRECTORIES",
    "DEFAULT_MAX_FILE_BYTES",
    "SCHEMA_VERSION",
    "TEST_DIRECTORY_NAMES",
    "ClassInfo",
    "Diagnostic",
    "DiagnosticCategory",
    "DiscoveryOptions",
    "DiscoveryResult",
    "FunctionInfo",
    "ImportInfo",
    "ParsedFile",
    "RepositoryAnalysis",
    "RepositoryStatistics",
    "SourceFile",
    "SourceKind",
    "analyze_repository",
    "classify_path",
    "discover_python_files",
    "parse_file",
    "parse_source",
    "validate_root",
]
