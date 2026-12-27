
"""Fail-closed mutation-aware test selection for audited pure Python tests.

This module only makes selection decisions. A positive decision does not
authorize skipping tests until the mutation engine also enforces isolated
pytest execution and validates the complete baseline collection.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path

from catch.selection.contract import audit_pure_test_contract

_ALLOWED_ROOT_ENTRIES = frozenset(
    {
        "src",
        "tests",
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        ".pytest_cache",
    }
)


@dataclass(frozen=True, slots=True)
class MutationSelection:
    """Conservative selection decision for one mutated source file."""

    status: str
    selected: tuple[str, ...]
    excluded: tuple[str, ...]
    reasons: tuple[str, ...]

    @property
    def optimized(self) -> bool:
        return self.status == "optimized"


def _fallback(reason: str) -> MutationSelection:
    return MutationSelection(
        status="fallback",
        selected=(),
        excluded=(),
        reasons=(reason,),
    )


def _workspace_is_restricted(root: Path) -> bool:
    """Reject unexpected workspace files and potential pytest hooks."""

    for entry in root.iterdir():
        if entry.name not in _ALLOWED_ROOT_ENTRIES:
            return False

        if entry.is_symlink():
            return False

    for directory in (root / "src", root / "tests"):
        if not directory.is_dir() or directory.is_symlink():
            return False

        for entry in directory.rglob("*"):
            if entry.is_symlink():
                return False

            if entry.is_file() and entry.suffix != ".py":
                return False

    return True


def select_mutation_tests(
    root: Path,
    mutated_file: str,
    *,
    baseline_nodes: tuple[str, ...],
) -> MutationSelection:
    """Select audited tests associated with the mutated source module.

    Every ambiguous or unsupported case returns a full-suite fallback.
    This function does not execute project code or pytest.
    """

    if not baseline_nodes:
        return _fallback("Baseline collection is empty")

    if len(set(baseline_nodes)) != len(baseline_nodes):
        return _fallback("Duplicate baseline test identifiers")

    try:
        root = root.resolve(strict=True)

        relative = Path(mutated_file)

        if (
            relative.is_absolute()
            or not relative.parts
            or any(part in ("", ".", "..") for part in relative.parts)
            or "\\" in mutated_file
            or ":" in mutated_file
            or "\x00" in mutated_file
        ):
            return _fallback("Unsafe mutated source path")

        if not _workspace_is_restricted(root):
            return _fallback("Unsupported workspace files or pytest configuration")

        source_path = root / relative

        if (
            not source_path.is_file()
            or source_path.is_symlink()
            or not source_path.resolve().is_relative_to(root)
        ):
            return _fallback("Mutated source is not a safe regular file")

        audit = audit_pure_test_contract(root)

        if not audit.eligible:
            return MutationSelection(
                status="fallback",
                selected=(),
                excluded=(),
                reasons=audit.reasons,
            )

        mapping = dict(audit.test_sources)
        audited_nodes = set(mapping)

        if set(baseline_nodes) != audited_nodes:
            return _fallback("Baseline collection differs from audited tests")

        normalized = relative.as_posix()

        if normalized not in set(mapping.values()):
            return _fallback("Mutated file is outside the audited source set")

        source_tree = ast.parse(source_path.read_text(encoding="utf-8"))

        if not source_tree.body or any(
            not isinstance(node, ast.FunctionDef) for node in source_tree.body
        ):
            return _fallback("Unsupported mutated source structure")

        selected = tuple(
            sorted(
                node
                for node, source in mapping.items()
                if source == normalized
            )
        )

        excluded = tuple(sorted(audited_nodes.difference(selected)))

        if not selected:
            return _fallback("No impacted tests identified")

        if not excluded:
            return _fallback("Selection would not reduce test execution")

        return MutationSelection(
            status="optimized",
            selected=selected,
            excluded=excluded,
            reasons=(),
        )

    except (OSError, ValueError, UnicodeError, SyntaxError):
        return _fallback("Mutation selection could not be safely validated")
