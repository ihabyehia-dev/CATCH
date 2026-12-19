"""Repository-wide bounded static analysis, separate from legacy schema v1."""

from __future__ import annotations

import ast
import os
import stat
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from catch.config import CatchConfig
from catch.lens.analyzer import classify_path
from catch.lens.discovery import (
    discover_python_files,
    is_link,
    relative_posix,
    validate_root,
)
from catch.lens.models import (
    Diagnostic,
    DiagnosticCategory,
    RepositoryAnalysis,
    RepositoryStatistics,
    SourceFile,
    SourceKind,
)
from catch.lens.parser import decode_source, parse_source


@dataclass(frozen=True)
class ResourceUsage:
    discovered_files: int = 0
    analyzed_files: int = 0
    bytes_read: int = 0
    ast_nodes: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "discovered_files": self.discovered_files,
            "analyzed_files": self.analyzed_files,
            "bytes_read": self.bytes_read,
            "ast_nodes": self.ast_nodes,
        }


@dataclass(frozen=True)
class BudgetResult:
    analysis: RepositoryAnalysis
    usage: ResourceUsage
    complete: bool
    exceeded: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "budget_schema_version": 1,
            "complete": self.complete,
            "exceeded": list(self.exceeded),
            "usage": self.usage.to_dict(),
            "analysis": self.analysis.to_dict(),
        }


def _limit(
    diagnostics: list[Diagnostic],
    exceeded: list[str],
    name: str,
    path: str | None = None,
) -> None:
    if name not in exceeded:
        exceeded.append(name)
        diagnostics.append(
            Diagnostic(
                DiagnosticCategory.RESOURCE_LIMIT,
                f"{name} budget exhausted; analysis incomplete",
                path,
            )
        )


def analyze_repository_bounded(root: Path | str, config: CatchConfig) -> BudgetResult:
    """Apply strict file/byte/node ceilings; elapsed-time checks are best effort.

    Discovery's existing entry cap still applies. AST parsing is not preemptible;
    an AST node ceiling is checked after parsing, before extracting facts.
    """
    started = time.monotonic()
    directory = validate_root(root)
    discovery = discover_python_files(directory, config.discovery_options())
    diagnostics = list(discovery.diagnostics)
    exceeded: list[str] = []
    files: list[SourceFile] = []
    discovered = len(discovery.files)
    read_bytes = 0
    node_count = 0
    analyzed = 0

    if any(d.category == DiagnosticCategory.RESOURCE_LIMIT for d in diagnostics):
        _limit(diagnostics, exceeded, "max_entries")

    candidates = discovery.files
    if (
        config.max_discovered_files is not None
        and discovered > config.max_discovered_files
    ):
        _limit(diagnostics, exceeded, "max_discovered_files")
        candidates = candidates[: config.max_discovered_files]

    for path in candidates:
        relative = relative_posix(path, directory)
        if (
            config.max_duration_seconds is not None
            and time.monotonic() - started >= config.max_duration_seconds
        ):
            _limit(diagnostics, exceeded, "max_duration_seconds", relative)
            break
        if (
            config.max_analyzed_files is not None
            and analyzed >= config.max_analyzed_files
        ):
            _limit(diagnostics, exceeded, "max_analyzed_files", relative)
            break
        if config.max_ast_nodes is not None and node_count >= config.max_ast_nodes:
            _limit(diagnostics, exceeded, "max_ast_nodes", relative)
            break
        if config.max_total_bytes is not None and read_bytes >= config.max_total_bytes:
            _limit(diagnostics, exceeded, "max_total_bytes", relative)
            break
        try:
            info = path.lstat()
            if (
                is_link(info)
                or not stat.S_ISREG(info.st_mode)
                or path.resolve(strict=True) != path
            ):
                diagnostics.append(
                    Diagnostic(
                        DiagnosticCategory.SKIPPED_SYMLINK,
                        "file changed or is a link; not followed",
                        relative,
                    )
                )
                continue
            if info.st_size > config.max_file_bytes:
                diagnostics.append(
                    Diagnostic(
                        DiagnosticCategory.TOO_LARGE,
                        "file exceeds max_file_bytes",
                        relative,
                    )
                )
                continue
            remaining = (
                config.max_total_bytes - read_bytes
                if config.max_total_bytes is not None
                else config.max_file_bytes
            )
            if info.st_size > remaining:
                _limit(diagnostics, exceeded, "max_total_bytes", relative)
                break
            flags = (
                os.O_RDONLY
                | getattr(os, "O_BINARY", 0)
                | getattr(os, "O_NOFOLLOW", 0)
                | getattr(os, "O_NONBLOCK", 0)
            )
            fd = os.open(path, flags)
            try:
                opened = os.fstat(fd)
                if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(
                    info, opened
                ):
                    diagnostics.append(
                        Diagnostic(
                            DiagnosticCategory.UNREADABLE,
                            "source changed before opening",
                            relative,
                        )
                    )
                    continue
                with os.fdopen(fd, "rb", closefd=False) as stream:
                    raw = stream.read(min(config.max_file_bytes, remaining) + 1)
            finally:
                os.close(fd)
            if len(raw) > min(config.max_file_bytes, remaining):
                if len(raw) > remaining:
                    _limit(diagnostics, exceeded, "max_total_bytes", relative)
                    break
                diagnostics.append(
                    Diagnostic(
                        DiagnosticCategory.TOO_LARGE,
                        "file exceeds max_file_bytes",
                        relative,
                    )
                )
                continue
        except (OSError, RuntimeError, ValueError):
            diagnostics.append(
                Diagnostic(
                    DiagnosticCategory.UNREADABLE, "source could not be read", relative
                )
            )
            continue

        read_bytes += len(raw)
        text, error = decode_source(raw)
        if text is None:
            diagnostics.append(
                Diagnostic(
                    DiagnosticCategory.UNDECODABLE,
                    error.message if error else "invalid encoding",
                    relative,
                )
            )
            analyzed += 1
            continue
        try:
            tree = ast.parse(text, filename=relative)
            count = sum(1 for _ in ast.walk(tree))
        except (SyntaxError, RecursionError, ValueError, UnicodeError):
            count = 0
        if (
            config.max_ast_nodes is not None
            and node_count + count > config.max_ast_nodes
        ):
            _limit(diagnostics, exceeded, "max_ast_nodes", relative)
            break
        node_count += count
        parsed = parse_source(text, display_path=relative)
        files.append(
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
        analyzed += 1

    if (
        config.max_duration_seconds is not None
        and time.monotonic() - started >= config.max_duration_seconds
    ):
        _limit(diagnostics, exceeded, "max_duration_seconds")
    stats = RepositoryStatistics(
        files_total=len(files),
        files_source=sum(f.kind is SourceKind.SOURCE for f in files),
        files_test=sum(f.kind is SourceKind.TEST for f in files),
        lines_total=sum(f.line_count for f in files),
        functions_total=sum(len(f.functions) for f in files),
        classes_total=sum(len(f.classes) for f in files),
        imports_total=sum(len(f.imports) for f in files),
        diagnostics_total=len(diagnostics) + sum(len(f.diagnostics) for f in files),
        skipped_paths_total=len(discovery.skipped_paths),
    )
    analysis = RepositoryAnalysis(
        ".", tuple(files), discovery.skipped_paths, tuple(diagnostics), stats
    )
    return BudgetResult(
        analysis,
        ResourceUsage(discovered, analyzed, read_bytes, node_count),
        not exceeded,
        tuple(exceeded),
    )
