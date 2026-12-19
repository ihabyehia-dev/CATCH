"""Public typed Lens APIs for repository and control-flow analysis."""

from catch.lens.analyzer import (
    TEST_DIRECTORY_NAMES,
    analyze_repository,
    classify_path,
)
from catch.lens.circular import (
    CircularDependencies,
    find_circular_dependencies,
)
from catch.lens.control_flow import (
    ComplexityFact,
    ControlFlowAnalysis,
    FlowFact,
    analyze_control_flow,
)
from catch.lens.dependencies import (
    DependencyAnalysis,
    analyze_dependencies,
)
from catch.lens.discovery import (
    DEFAULT_IGNORED_DIRECTORIES,
    DEFAULT_MAX_FILE_BYTES,
    DiscoveryOptions,
    DiscoveryResult,
    discover_python_files,
    validate_root,
)
from catch.lens.flow_repository import (
    FileControlFlow,
    RepositoryControlFlow,
    analyze_repository_control_flow,
)
from catch.lens.graph import (
    DependencyEdge,
    DependencyGraph,
    build_dependency_graph,
)
from catch.lens.imports import (
    ImportResolution,
    ImportResolutionResult,
    ImportResolutionStatus,
    resolve_import,
    resolve_imports,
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
from catch.lens.modules import (
    ModuleIndex,
    ModuleIndexOptions,
    build_module_index,
)
from catch.lens.parser import (
    ParsedFile,
    parse_file,
    parse_source,
)

__all__ = [
    "DEFAULT_IGNORED_DIRECTORIES",
    "DEFAULT_MAX_FILE_BYTES",
    "SCHEMA_VERSION",
    "TEST_DIRECTORY_NAMES",
    "analyze_control_flow",
    "analyze_dependencies",
    "analyze_repository",
    "analyze_repository_control_flow",
    "build_dependency_graph",
    "build_module_index",
    "CircularDependencies",
    "classify_path",
    "ClassInfo",
    "ComplexityFact",
    "ControlFlowAnalysis",
    "DependencyAnalysis",
    "DependencyEdge",
    "DependencyGraph",
    "Diagnostic",
    "DiagnosticCategory",
    "discover_python_files",
    "DiscoveryOptions",
    "DiscoveryResult",
    "FileControlFlow",
    "find_circular_dependencies",
    "FlowFact",
    "FunctionInfo",
    "ImportInfo",
    "ImportResolution",
    "ImportResolutionResult",
    "ImportResolutionStatus",
    "ModuleIndex",
    "ModuleIndexOptions",
    "parse_file",
    "parse_source",
    "ParsedFile",
    "RepositoryAnalysis",
    "RepositoryControlFlow",
    "RepositoryStatistics",
    "resolve_import",
    "resolve_imports",
    "SourceFile",
    "SourceKind",
    "validate_root",
]
