"""Deterministic, non-executing discovery of Python source files."""

from __future__ import annotations

import fnmatch
import os
import stat
from dataclasses import dataclass, field
from itertools import islice
from pathlib import Path

from catch.errors import InvalidPathReason, InvalidRepositoryError
from catch.lens.models import Diagnostic, DiagnosticCategory

DEFAULT_IGNORED_DIRECTORIES: frozenset[str] = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".tox",
        ".nox",
        ".venv",
        "venv",
        "env",
        "node_modules",
        "__pycache__",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        "build",
        "dist",
        ".idea",
        ".vscode",
        "site-packages",
    }
)
DEFAULT_IGNORED_DIRECTORY_GLOBS = ("*.egg-info",)
DEFAULT_MAX_FILE_BYTES = 2 * 1024 * 1024
DEFAULT_MAX_ENTRIES = 100_000


@dataclass(frozen=True)
class DiscoveryOptions:
    ignored_directory_names: frozenset[str] = field(
        default_factory=lambda: DEFAULT_IGNORED_DIRECTORIES
    )
    ignored_directory_globs: tuple[str, ...] = DEFAULT_IGNORED_DIRECTORY_GLOBS
    ignored_file_globs: tuple[str, ...] = ()
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES
    max_entries: int = DEFAULT_MAX_ENTRIES

    def __post_init__(self) -> None:
        if not 1 <= self.max_entries <= 10_000_000:
            raise ValueError("max_entries must be between 1 and 10000000")
        if self.max_file_bytes < 0:
            raise ValueError("max_file_bytes must not be negative")

    def is_ignored_directory(self, name: str) -> bool:
        return name in self.ignored_directory_names or any(
            fnmatch.fnmatchcase(name, pattern)
            for pattern in self.ignored_directory_globs
        )


@dataclass(frozen=True)
class DiscoveryResult:
    files: tuple[Path, ...]
    skipped_paths: tuple[str, ...]
    diagnostics: tuple[Diagnostic, ...]


def validate_root(path: Path | str) -> Path:
    candidate = Path(path)
    try:
        resolved = candidate.expanduser().resolve(strict=True)
        if not resolved.is_dir():
            raise InvalidRepositoryError(candidate, InvalidPathReason.NOT_A_DIRECTORY)
    except FileNotFoundError as exc:
        raise InvalidRepositoryError(candidate, InvalidPathReason.NOT_FOUND) from exc
    except NotADirectoryError as exc:
        raise InvalidRepositoryError(
            candidate, InvalidPathReason.NOT_A_DIRECTORY
        ) from exc
    except (OSError, RuntimeError, ValueError) as exc:
        raise InvalidRepositoryError(candidate, InvalidPathReason.UNRESOLVED) from exc
    return resolved


def relative_posix(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def is_link(info: os.stat_result) -> bool:
    """Reject symlinks and Windows reparse points, including junctions."""
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _symlink_message(entry: Path, root: Path) -> str:
    try:
        target = entry.resolve(strict=False)
    except (OSError, RuntimeError, ValueError):
        return "symbolic link could not be resolved; not followed"
    if not target.is_relative_to(root):
        return "symbolic link target is outside the repository root; not followed"
    return "symbolic link or reparse point not followed"


def discover_python_files(root: Path, options: DiscoveryOptions) -> DiscoveryResult:
    """Validate the root and collect regular Python files without reading content."""
    root = validate_root(root)
    files: list[Path] = []
    skipped: list[str] = []
    diagnostics: list[Diagnostic] = []
    stack = [root]
    remaining = options.max_entries
    while stack:
        directory = stack.pop()
        relative = relative_posix(directory, root)
        try:
            if directory != root and (
                is_link(directory.lstat())
                or directory.resolve(strict=True) != directory
            ):
                skipped.append(relative)
                diagnostics.append(
                    Diagnostic(
                        DiagnosticCategory.SKIPPED_SYMLINK,
                        "directory changed or is a link; not followed",
                        relative,
                    )
                )
                continue
            # Consume at most the remaining budget plus a sentinel entry. If a
            # directory does not fit, process none of it: selecting an arbitrary
            # prefix would depend on filesystem enumeration order.
            with os.scandir(directory) as scan:
                names = [entry.name for entry in islice(scan, remaining + 1)]
            if len(names) > remaining:
                diagnostics.append(
                    Diagnostic(
                        DiagnosticCategory.RESOURCE_LIMIT,
                        "repository entry budget exhausted; discovery incomplete",
                        relative,
                    )
                )
                break
            remaining -= len(names)
            entries = [directory / name for name in sorted(names)]
        except (OSError, RuntimeError, ValueError):
            diagnostics.append(
                Diagnostic(
                    DiagnosticCategory.UNREADABLE_DIRECTORY,
                    "directory could not be read",
                    relative,
                )
            )
            continue
        for entry in entries:
            relative = relative_posix(entry, root)
            try:
                info = entry.lstat()
                if is_link(info):
                    skipped.append(relative)
                    diagnostics.append(
                        Diagnostic(
                            DiagnosticCategory.SKIPPED_SYMLINK,
                            _symlink_message(entry, root),
                            relative,
                        )
                    )
                elif stat.S_ISDIR(info.st_mode):
                    if not options.is_ignored_directory(entry.name):
                        stack.append(entry)
                elif (
                    stat.S_ISREG(info.st_mode)
                    and entry.suffix == ".py"
                    and not any(
                        fnmatch.fnmatchcase(relative, pattern)
                        or fnmatch.fnmatchcase(entry.name, pattern)
                        for pattern in options.ignored_file_globs
                    )
                ):
                    if not entry.resolve(strict=True).is_relative_to(root):
                        skipped.append(relative)
                        diagnostics.append(
                            Diagnostic(
                                DiagnosticCategory.SKIPPED_SYMLINK,
                                "resolved path escapes repository root",
                                relative,
                            )
                        )
                    else:
                        files.append(entry)
            except (OSError, RuntimeError, ValueError):
                diagnostics.append(
                    Diagnostic(
                        DiagnosticCategory.UNREADABLE,
                        "entry could not be inspected",
                        relative,
                    )
                )
    return DiscoveryResult(
        tuple(sorted(files, key=lambda path: relative_posix(path, root))),
        tuple(sorted(skipped)),
        tuple(
            sorted(
                diagnostics,
                key=lambda item: (item.path or "", item.category.value, item.message),
            )
        ),
    )
