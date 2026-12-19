"""Lens result models, repository discovery and Python parsing."""

from catch.lens.control_flow import (
    ComplexityFact,
    ControlFlowAnalysis,
    FlowFact,
    analyze_control_flow,
)

from catch.lens.flow_repository import (
    FileControlFlow,
    RepositoryControlFlow,
    analyze_repository_control_flow,
)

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

# Additive Phase 2A public API; existing Lens entry points remain unchanged.
from catch.lens.circular import CircularDependencies, find_circular_dependencies
from catch.lens.dependencies import DependencyAnalysis, analyze_dependencies
from catch.lens.graph import DependencyEdge, DependencyGraph, build_dependency_graph
from catch.lens.imports import (
    ImportResolution,
    ImportResolutionResult,
    ImportResolutionStatus,
    resolve_import,
    resolve_imports,
)
from catch.lens.modules import ModuleIndex, ModuleIndexOptions, build_module_index

__all__ += [
    "CircularDependencies",
    "DependencyAnalysis",
    "DependencyEdge",
    "DependencyGraph",
    "ImportResolution",
    "ImportResolutionResult",
    "ImportResolutionStatus",
    "ModuleIndex",
    "ModuleIndexOptions",
    "analyze_dependencies",
    "build_dependency_graph",
    "build_module_index",
    "find_circular_dependencies",
    "resolve_import",
    "resolve_imports",
]

# Additive Phase 2B API. Existing schema v1 remains unchanged.
__all__ += [
    "ComplexityFact",
    "ControlFlowAnalysis",
    "FlowFact",
    "analyze_control_flow",
]

__all__ += [
    "FileControlFlow",
    "RepositoryControlFlow",
    "analyze_repository_control_flow",
]
