"""Bounded Git detection and fail-closed static test selection.

No repository code is executed. Static evidence never authorizes skipping tests:
per-test observed coverage is required for that, and is not yet collected.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from catch.lens.dependencies import analyze_dependencies
from catch.lens.discovery import validate_root
from catch.lens.models import SourceKind
from catch.runtime.backends._support import controlled_environment


@dataclass(frozen=True, slots=True)
class Change:
    path: str
    status: str
    old_path: str | None = None

    def to_dict(self) -> dict[str, str | None]:
        return {"path": self.path, "status": self.status, "old_path": self.old_path}


@dataclass(frozen=True, slots=True)
class SelectionResult:
    changes: tuple[Change, ...]
    impacted_modules: tuple[str, ...]
    selected_tests: tuple[str, ...]
    excluded_tests: tuple[str, ...]
    reasons: tuple[str, ...]
    fallback: bool
    mode: str
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "mode": self.mode,
            "changes": [change.to_dict() for change in self.changes],
            "impacted_modules": list(self.impacted_modules),
            "selected_tests": list(self.selected_tests),
            "excluded_tests": list(self.excluded_tests),
            "reasons": list(self.reasons),
            "fallback_full_suite": self.fallback,
            "error": self.error,
        }


def _git(root: Path, *args: str) -> bytes:
    try:
        completed = subprocess.run(
            [
                "git",
                "-c",
                "core.quotepath=false",
                "-c",
                "core.hooksPath=/dev/null",
                *args,
            ],
            cwd=root,
            capture_output=True,
            timeout=15,
            check=False,
            env=controlled_environment(
                overrides={
                    "GIT_OPTIONAL_LOCKS": "0",
                    "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_CONFIG_GLOBAL": os.devnull,
                }
            ),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError("Git unavailable or timed out") from exc
    if completed.returncode:
        raise ValueError("Git command failed; check repository and revisions")
    if len(completed.stdout) > 8_000_000:
        raise ValueError("Git output exceeds safe limit")
    return completed.stdout


def _valid_path(value: str) -> str:
    if (
        not value
        or value.startswith("/")
        or "\\" in value
        or ":" in value
        or any(part in ("", ".", "..") for part in value.split("/"))
    ):
        raise ValueError("Unsafe path in Git output")
    return value


def _parse_name_status(raw: bytes) -> list[Change]:
    fields = raw.split(b"\0")
    if fields[-1] != b"":
        raise ValueError("Malformed Git output")
    fields.pop()
    changes: list[Change] = []
    i = 0
    while i < len(fields):
        status = fields[i].decode("ascii", "strict")
        i += 1
        if not status or status[0] not in "ACDMRTUXB" or len(status) > 8:
            raise ValueError("Invalid Git status")
        if status[0] in "RC":
            if i + 1 >= len(fields):
                raise ValueError("Truncated Git rename")
            old = _valid_path(fields[i].decode("utf-8", "surrogateescape"))
            new = _valid_path(fields[i + 1].decode("utf-8", "surrogateescape"))
            changes.append(Change(new, status[0], old))
            i += 2
        else:
            if i >= len(fields):
                raise ValueError("Truncated Git change")
            changes.append(
                Change(
                    _valid_path(fields[i].decode("utf-8", "surrogateescape")), status[0]
                )
            )
            i += 1
    return changes


def detect_changes(root: Path, *, base: str | None = None) -> tuple[Change, ...]:
    """Compare a revision to HEAD, or inspect staged/unstaged/untracked work."""
    root = validate_root(root)
    records: list[Change] = []
    if base is not None:
        if not base or base.startswith("-") or "\x00" in base:
            raise ValueError("Invalid base revision")
        _git(root, "rev-parse", "--verify", "--end-of-options", base + "^{commit}")
        # Compare against the working tree, not just HEAD. This includes both
        # committed and uncommitted tracked edits relative to the baseline.
        records.extend(
            _parse_name_status(
                _git(root, "diff", "--name-status", "-z", "--find-renames", base, "--")
            )
        )
        # A staged deletion followed by a new untracked file at the same path
        # must still be treated as a change; keep both observations.
        records.extend(
            _parse_name_status(
                _git(
                    root,
                    "diff",
                    "--cached",
                    "--name-status",
                    "-z",
                    "--find-renames",
                    base,
                    "--",
                )
            )
        )
    else:
        records.extend(
            _parse_name_status(
                _git(
                    root, "diff", "--name-status", "-z", "--find-renames", "HEAD", "--"
                )
            )
        )
    untracked = _git(root, "ls-files", "--others", "--exclude-standard", "-z")
    for raw in untracked.split(b"\0"):
        if raw:
            records.append(
                Change(_valid_path(raw.decode("utf-8", "surrogateescape")), "A")
            )
    return tuple(
        sorted(set(records), key=lambda c: (c.path, c.status, c.old_path or ""))
    )


def select_tests(
    root: Path, *, base: str | None = None, mode: str = "conservative"
) -> SelectionResult:
    """Compute static impact; fail closed to full-suite until per-test evidence exists."""
    if mode not in ("full", "conservative", "optimized"):
        raise ValueError("Unsupported selection mode")
    changes: tuple[Change, ...] = ()
    try:
        root = validate_root(root)
        changes = detect_changes(root, base=base)
        analysis = analyze_dependencies(root)
        tests = tuple(
            sorted(
                f.path
                for f in analysis.repository.files
                if f.kind is SourceKind.TEST
                and f.path.endswith(".py")
                and not f.path.endswith("conftest.py")
            )
        )
        index = analysis.module_index
        affected_paths = {c.path for c in changes}
        affected_paths.update(c.old_path for c in changes if c.old_path)
        modules = {
            candidate.module
            for entry in index.modules
            for candidate in entry.candidates
            if candidate.path in affected_paths
        }
        edges = (*analysis.graph.edges, *analysis.graph.possible_edges)
        previous: set[str] = set()
        while previous != modules:
            previous = set(modules)
            modules.update(e.source for e in edges if e.target in modules)
        reasons = [
            "Per-test coverage evidence is unavailable; full-suite fallback required"
        ]
        if (
            analysis.repository.has_diagnostics
            or analysis.graph.unresolved_imports
            or analysis.graph.invalid_relative_imports
        ):
            reasons.append("Static analysis contains diagnostics or unresolved imports")
        if any(
            c.path.endswith((".toml", ".ini", ".cfg", ".txt", ".lock"))
            or c.path.endswith("conftest.py")
            for c in changes
        ):
            reasons.append("Configuration, dependency, or shared fixture change")
        if mode == "full":
            reasons.append("Full-suite mode requested")
        return SelectionResult(
            changes, tuple(sorted(modules)), tests, (), tuple(reasons), True, mode
        )
    except (ValueError, OSError, RuntimeError) as exc:
        return SelectionResult(
            changes,
            (),
            (),
            (),
            ("Analysis unavailable; full-suite fallback required",),
            True,
            mode,
            f"{type(exc).__name__}: {exc}",
        )
