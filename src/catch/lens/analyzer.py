"""Lens orchestration: discover, parse, classify and aggregate."""

from __future__ import annotations

from pathlib import Path, PurePosixPath

from catch.lens.cache import AnalysisCache
from catch.lens.discovery import (
    DiscoveryOptions,
    discover_python_files,
    relative_posix,
    validate_root,
)
from catch.lens.models import (
    RepositoryAnalysis,
    RepositoryStatistics,
    SourceFile,
    SourceKind,
)
from catch.lens.parser import parse_file

TEST_DIRECTORY_NAMES = frozenset({"tests", "test", "testing"})


def classify_path(relative_path: str) -> SourceKind:
    path = PurePosixPath(relative_path)
    name = path.name
    if (
        (name.startswith("test_") and name.endswith(".py"))
        or name.endswith("_test.py")
        or name == "conftest.py"
    ):
        return SourceKind.TEST
    if any(part in TEST_DIRECTORY_NAMES for part in path.parts[:-1]):
        return SourceKind.TEST
    return SourceKind.SOURCE


def analyze_repository(
    root: Path | str,
    *,
    options: DiscoveryOptions | None = None,
    cache: AnalysisCache | None = None,
) -> RepositoryAnalysis:
    resolved_root = validate_root(root)
    active_options = options or DiscoveryOptions()
    discovery = discover_python_files(resolved_root, active_options)
    source_files: list[SourceFile] = []
    for path in discovery.files:
        relative = relative_posix(path, resolved_root)
        parsed = parse_file(
            path,
            relative,
            active_options.max_file_bytes,
            root=resolved_root,
            cache=cache,
        )
        source_files.append(
            SourceFile(
                relative,
                classify_path(relative),
                parsed.line_count,
                parsed.functions,
                parsed.classes,
                parsed.imports,
                parsed.diagnostics,
            )
        )
    source_files.sort(key=lambda item: item.path)
    statistics = RepositoryStatistics(
        files_total=len(source_files),
        files_source=sum(1 for item in source_files if item.kind is SourceKind.SOURCE),
        files_test=sum(1 for item in source_files if item.kind is SourceKind.TEST),
        lines_total=sum(item.line_count for item in source_files),
        functions_total=sum(len(item.functions) for item in source_files),
        classes_total=sum(len(item.classes) for item in source_files),
        imports_total=sum(len(item.imports) for item in source_files),
        diagnostics_total=len(discovery.diagnostics)
        + sum(len(item.diagnostics) for item in source_files),
        skipped_paths_total=len(discovery.skipped_paths),
    )
    return RepositoryAnalysis(
        ".",
        tuple(source_files),
        discovery.skipped_paths,
        discovery.diagnostics,
        statistics,
    )
