"""Fail-closed coverage-backed test selection and secure execution integration."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from catch.lens.dependencies import analyze_dependencies
from catch.lens.discovery import validate_root
from catch.pipeline import PipelineResult, run_pipeline
from catch.runtime.backends.base import ExecutionBackend
from catch.selection.contract import audit_pure_test_contract
from catch.selection.engine import SelectionResult, select_tests
from catch.selection.evidence import fingerprint, load_evidence


@dataclass(frozen=True)
class IntelligentSelection:
    selection: SelectionResult
    selected_nodes: tuple[str, ...]
    excluded_nodes: tuple[str, ...]
    evidence_status: str
    estimated_full_seconds: float | None
    estimated_selected_seconds: float | None
    fallback_reasons: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "selection": self.selection.to_dict(),
            "selected_nodes": list(self.selected_nodes),
            "excluded_nodes": list(self.excluded_nodes),
            "evidence_status": self.evidence_status,
            "estimated_full_seconds": self.estimated_full_seconds,
            "estimated_selected_seconds": self.estimated_selected_seconds,
            "fallback_reasons": list(self.fallback_reasons),
            "estimated_saved_seconds": (
                self.estimated_full_seconds - self.estimated_selected_seconds
                if self.estimated_full_seconds is not None
                and self.estimated_selected_seconds is not None
                else None
            ),
        }


def intelligent_select(
    root: Path,
    *,
    base: str | None = None,
    mode: str = "conservative",
    evidence_path: Path | None = None,
) -> IntelligentSelection:
    root = validate_root(root)
    preliminary = select_tests(root, base=base, mode=mode)
    if mode == "full" or preliminary.error or evidence_path is None:
        return IntelligentSelection(preliminary, (), (), "unavailable", None, None)
    try:
        evidence = load_evidence(evidence_path)
        # Stable files (tests, fixtures, config, dependency declarations) must
        # remain byte-identical; ordinary production source may change.
        if evidence.get("stable_fingerprint") != fingerprint(root, stable_only=True):
            return IntelligentSelection(
                preliminary, (), (), "stale-tests-or-config", None, None
            )
        analysis = analyze_dependencies(root)
        if (
            analysis.repository.has_diagnostics
            or analysis.graph.unresolved_imports
            or analysis.graph.invalid_relative_imports
            or analysis.graph.possible_edges
        ):
            return IntelligentSelection(
                preliminary, (), (), "ambiguous-dependencies", None, None
            )
        changes = preliminary.changes
        if not changes:
            return IntelligentSelection(preliminary, (), (), "no-changes", None, None)
        if any(
            change.status not in ("M",)
            or not change.path.endswith(".py")
            or change.path.endswith(("conftest.py", "__init__.py"))
            or "test" in Path(change.path).parts
            or Path(change.path).name.startswith("test_")
            for change in changes
        ):
            return IntelligentSelection(
                preliminary, (), (), "structural-or-test-change", None, None
            )
        changed = {change.path for change in changes}
        impacted = set(changed)
        for entry in analysis.module_index.modules:
            if entry.name in preliminary.impacted_modules:
                impacted.update(candidate.path for candidate in entry.candidates)
        records = evidence["tests"]
        if any(not record["files"] for record in records.values()):
            return IntelligentSelection(
                preliminary, (), (), "incomplete-test-contexts", None, None
            )
        selected = {
            node
            for node, record in records.items()
            if node.split("::", 1)[0].replace("\\", "/") in impacted
            or set(record["files"]) & impacted
        }
        # Coverage cannot prove independence from dynamic external state. Only
        # permit optimization for projects with fully resolved static imports.
        # SAFETY GATE: observed per-test coverage describes past executions,
        # not all possible dependencies of the changed program. A modified
        # function can introduce a new import, branch, or indirect call that
        # affects a test absent from the previous coverage map. Until a
        # sound dependency proof is available, never exclude such tests.
        if mode == "optimized":
            contract = audit_pure_test_contract(root)
            reason = (
                "Pure-source audit passed, but pytest execution isolation is "
                "not yet enforced; full suite required"
                if contract.eligible
                else "Pure-source audit rejected: " + "; ".join(contract.reasons)
            )
            return IntelligentSelection(
                preliminary,
                (),
                (),
                "unsafe-to-exclude-tests",
                None,
                None,
                (reason,),
            )
        excluded = tuple(sorted(set(records) - selected))
        chosen = tuple(sorted(selected))
        if mode == "conservative":
            # Conservative mode never excludes tests based solely on observed
            # coverage: missing execution paths can conceal dependencies.
            return IntelligentSelection(
                preliminary, (), (), "conservative-full-suite", None, None
            )
        if not chosen:
            return IntelligentSelection(
                preliminary, (), (), "no-affected-tests-proven", None, None
            )
        full = sum(record["duration_seconds"] for record in records.values())
        partial = sum(records[node]["duration_seconds"] for node in chosen)
        return IntelligentSelection(
            preliminary, chosen, excluded, "valid", full, partial
        )
    except (ValueError, OSError, KeyError, TypeError) as exc:
        return IntelligentSelection(
            preliminary, (), (), f"invalid: {type(exc).__name__}", None, None
        )


def run_selected(
    backend: ExecutionBackend,
    root: Path,
    *,
    base: str | None = None,
    mode: str = "conservative",
    evidence_path: Path | None = None,
    trusted_local: bool = False,
) -> tuple[IntelligentSelection, PipelineResult]:
    """Use Phase 3 security and single-instrumented pytest execution."""
    decision = intelligent_select(
        root, base=base, mode=mode, evidence_path=evidence_path
    )
    pytest_args = decision.selected_nodes if decision.evidence_status == "valid" else ()
    result = run_pipeline(backend, root, args=pytest_args, trusted_local=trusted_local)
    return decision, result
