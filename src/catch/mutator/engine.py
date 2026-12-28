"""Bounded mutation-testing engine using Runtime-isolated workspaces."""

from __future__ import annotations

import ast
import contextlib
import hashlib
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path
from typing import Any

from catch.forge.generator import (
    MAX_SOURCE_BYTES,
    ForgeError,
    _read_source,
    _safe_module_path,
)
from catch.forge.generator import source_modules as discover_source_modules
from catch.lens.discovery import validate_root
from catch.mutator.cache import collect_mutants_incrementally
from catch.mutator.operators import MutantSpec, apply_mutant
from catch.runtime.backends._snapshot import (
    SnapshotError,
    authorized_workspace_snapshot,
)
from catch.runtime.backends.base import ExecutionBackend
from catch.runtime.backends.local import LocalBackend
from catch.runtime.enums import ExecutionOutcome
from catch.runtime.models import ExecutionBudget
from catch.selection.mutation import select_mutation_tests
from catch.testing.pytest_adapter import run_pytest

MUTATOR_SCHEMA_VERSION = 1
_MAX_COLLECTED_SITES = 1000
_MAX_SKIPPED_RECORDS = 200
_DEFAULT_MAX_FILES = 50
_MAX_WORKERS = 16

SCORE_DEFINITION = (
    "mutation_score = 100 * killed / (killed + survived); invalid, timed-out, "
    "execution-error, unsupported, skipped and inconclusive mutants are excluded "
    "from the denominator and invalid mutants are never counted as killed"
)


class MutantStatus(StrEnum):
    KILLED = "killed"
    SURVIVED = "survived"
    INVALID = "invalid"
    TIMED_OUT = "timed-out"
    EXECUTION_ERROR = "execution-error"
    UNSUPPORTED = "unsupported"
    SKIPPED = "skipped"
    INCONCLUSIVE = "inconclusive"


@dataclass(frozen=True, slots=True)
class MutantResult:
    id: str
    file: str
    line: int
    column: int
    operator: str
    original: str
    replacement: str
    description: str
    status: MutantStatus
    detail: str = ""
    tests: dict[str, int] | None = None
    reused_baseline_tests: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "file": self.file,
            "line": self.line,
            "column": self.column,
            "operator": self.operator,
            "original": self.original,
            "replacement": self.replacement,
            "description": self.description,
            "status": self.status.value,
            "detail": self.detail,
            "tests": self.tests,
            "reused_baseline_tests": self.reused_baseline_tests,
        }


@dataclass(frozen=True, slots=True)
class MutationReport:
    backend: str
    files: tuple[str, ...]
    baseline_ok: bool
    baseline: dict[str, Any]
    counts: dict[str, int]
    score: float | None
    results: tuple[MutantResult, ...]
    error: str = ""
    total_collected: int = 0
    truncated_sites: int = 0
    skipped_budget: int = 0
    original_preserved: bool = True
    workspace_cleaned: bool = True
    unsupported_constructs: int = 0
    max_mutants: int = 25
    max_per_file: int = 10
    timeout_seconds: float = 60.0
    selection_mode: str = "full"
    selected_mutants: int = 0
    fallback_mutants: int = 0
    selection_reasons: tuple[str, ...] = ()
    reused_baseline_tests: int = 0
    workers: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": MUTATOR_SCHEMA_VERSION,
            "backend": self.backend,
            "files": list(self.files),
            "baseline": {
                "ok": self.baseline_ok,
                **self.baseline,
            },
            "counts": dict(sorted(self.counts.items())),
            "score": self.score,
            "score_definition": SCORE_DEFINITION,
            "total_collected": self.total_collected,
            "truncated_sites": self.truncated_sites,
            "skipped_budget": self.skipped_budget,
            "original_preserved": self.original_preserved,
            "workspace_cleaned": self.workspace_cleaned,
            "unsupported_constructs": self.unsupported_constructs,
            "budget": {
                "max_mutants": self.max_mutants,
                "max_per_file": self.max_per_file,
                "timeout_seconds": self.timeout_seconds,
                "workers": self.workers,
            },
            "error": self.error,
            "selection": {
                "mode": self.selection_mode,
                "selected_mutants": self.selected_mutants,
                "fallback_mutants": self.fallback_mutants,
                "reasons": list(self.selection_reasons),
                "reused_baseline_tests": self.reused_baseline_tests,
            },
            "results": [result.to_dict() for result in self.results],
        }


def _file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _target_files(root: Path, files: tuple[str, ...] | None) -> tuple[str, ...]:
    if files is None:
        candidates = discover_source_modules(root)
    else:
        candidates = tuple(sorted({_safe_module_path(item) for item in files}))
    selected: list[str] = []
    for relative in candidates:
        path = root / relative
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Target file is not a regular file: {relative}")
        if not path.resolve(strict=True).is_relative_to(root):
            raise ValueError(f"Target file escapes repository: {relative}")
        selected.append(relative)
    return tuple(selected)


def _result_for(
    spec: MutantSpec,
    status: MutantStatus,
    detail: str = "",
    tests: dict[str, int] | None = None,
    reused_baseline_tests: int = 0,
) -> MutantResult:
    return MutantResult(
        id=spec.id,
        file=spec.file,
        line=spec.line,
        column=spec.column,
        operator=spec.operator.value,
        original=spec.original,
        replacement=spec.replacement,
        description=spec.description,
        status=status,
        detail=detail,
        tests=tests,
        reused_baseline_tests=reused_baseline_tests,
    )


@dataclass(frozen=True)
class _Outcome:
    status: MutantStatus
    detail: str
    tests: dict[str, int] | None
    cleaned: bool
    selected: bool = False
    fell_back: bool = False
    fallback_reason: str = ""
    reused_baseline_tests: int = 0


def _classify_pytest_result(
    execution: Any,
    report_complete: bool,
    error: str,
    *,
    counts: dict[str, int],
    failing_ids: tuple[str, ...],
) -> tuple[MutantStatus, str, dict[str, int] | None]:
    if execution.outcome is ExecutionOutcome.TIMEOUT:
        return MutantStatus.TIMED_OUT, "mutant run exceeded the execution timeout", None
    if execution.outcome not in (ExecutionOutcome.SUCCESS, ExecutionOutcome.FAILED):
        return (
            MutantStatus.EXECUTION_ERROR,
            f"execution outcome was {execution.outcome.value}",
            None,
        )
    if not report_complete:
        return (
            MutantStatus.EXECUTION_ERROR,
            error or "no complete structured pytest report was produced",
            None,
        )
    if counts.get("failed", 0) + counts.get("error", 0) > 0:
        failing = ", ".join(failing_ids[:5]) or "failing tests"
        return MutantStatus.KILLED, f"test failures observed: {failing}", dict(counts)
    if (
        counts.get("passed", 0)
        + counts.get("skipped", 0)
        + counts.get("xfail", 0)
        + counts.get("xpass", 0)
        > 0
    ):
        return (
            MutantStatus.SURVIVED,
            f"no test failed ({counts.get('passed', 0)} passed, "
            f"{counts.get('skipped', 0)} skipped, "
            f"{counts.get('xfail', 0)} xfailed, "
            f"{counts.get('xpass', 0)} xpassed)",
            dict(counts),
        )
    return (
        MutantStatus.INCONCLUSIVE,
        "no tests were executed for this mutant",
        dict(counts),
    )


def _baseline_reusable_for_unobserved_function(
    root: Path,
    file: str,
    original_tree: ast.AST,
    mutated_tree: ast.AST,
    baseline_nodes: tuple[str, ...],
) -> bool:
    """Prove that a changed literal-return function is never called by audited tests.

    This deliberately tiny proof applies only to the isolated pure-test contract.
    A changed module definition, imported function, or ambiguous AST fails closed.
    """
    if (
        not baseline_nodes
        or not isinstance(original_tree, ast.Module)
        or not isinstance(mutated_tree, ast.Module)
    ):
        return False
    from catch.selection.contract import audit_pure_test_contract
    from catch.selection.mutation import _workspace_is_restricted

    if not _workspace_is_restricted(root):
        return False
    audit = audit_pure_test_contract(root)
    if not audit.eligible or set(baseline_nodes) != {
        node for node, _ in audit.test_sources
    }:
        return False
    before = original_tree.body
    after = mutated_tree.body
    if len(before) != len(after):
        return False
    changed = [
        (left, right)
        for left, right in zip(before, after, strict=True)
        if ast.dump(left) != ast.dump(right)
    ]
    if len(changed) != 1:
        return False
    old_fn, new_fn = changed[0]
    if not isinstance(old_fn, ast.FunctionDef) or not isinstance(
        new_fn, ast.FunctionDef
    ):
        return False
    if old_fn.name != new_fn.name:
        return False
    # Only the literal return expression may differ. Everything else,
    # including function signatures, must remain byte-for-byte AST equivalent.
    if len(old_fn.body) != 1 or len(new_fn.body) != 1:
        return False
    if not isinstance(old_fn.body[0], ast.Return) or not isinstance(
        new_fn.body[0], ast.Return
    ):
        return False
    if not isinstance(old_fn.body[0].value, ast.Constant) or not isinstance(
        new_fn.body[0].value, ast.Constant
    ):
        return False
    old_copy = ast.FunctionDef(
        name=old_fn.name,
        args=old_fn.args,
        body=[ast.Return(value=ast.Constant(value=None))],
        decorator_list=old_fn.decorator_list,
        returns=old_fn.returns,
        type_comment=old_fn.type_comment,
        type_params=old_fn.type_params,
    )
    new_copy = ast.FunctionDef(
        name=new_fn.name,
        args=new_fn.args,
        body=[ast.Return(value=ast.Constant(value=None))],
        decorator_list=new_fn.decorator_list,
        returns=new_fn.returns,
        type_comment=new_fn.type_comment,
        type_params=new_fn.type_params,
    )
    if ast.dump(old_copy) != ast.dump(new_copy):
        return False
    # The contract permits only a single direct import and call per test.
    # If any test imports the changed function, the mutant must be executed.
    for node, source in audit.test_sources:
        if source != file:
            continue
        test_path = root / node.split("::", 1)[0]
        test_tree = ast.parse(test_path.read_text(encoding="utf-8"))
        import_node = test_tree.body[0]
        if not isinstance(import_node, ast.ImportFrom) or len(import_node.names) != 1:
            return False
        if import_node.names[0].name == old_fn.name:
            return False
    return True


def _evaluate_mutant(
    backend: ExecutionBackend,
    root: Path,
    spec: MutantSpec,
    source: str,
    *,
    original_tree: ast.AST | None = None,
    original_ast_dump: str | None = None,
    run_budget: ExecutionBudget,
    trusted_local: bool,
    python_executable: str,
    mutation_args: tuple[str, ...],
    selection_baseline_nodes: tuple[str, ...],
    baseline_passed_nodes: frozenset[str],
    snapshot_bytes: int,
    snapshot_entries: int,
) -> _Outcome:
    try:
        mutated = apply_mutant(source, spec, original_tree=original_tree)
    except (ValueError, TypeError, RecursionError):
        mutated = None
    if mutated is None:
        return _Outcome(
            MutantStatus.UNSUPPORTED, "mutation site could not be applied", None, True
        )
    if mutated == source:
        return _Outcome(
            MutantStatus.INVALID, "mutation produced no source change", None, True
        )
    try:
        original_tree = (
            original_tree
            if original_tree is not None
            else ast.parse(source, filename=spec.file)
        )
        mutated_tree = ast.parse(mutated, filename=spec.file)
        compile(mutated_tree, spec.file, "exec")
    except (SyntaxError, ValueError, TypeError, RecursionError):
        return _Outcome(
            MutantStatus.INVALID, "mutated source failed syntax validation", None, True
        )
    if (
        original_ast_dump if original_ast_dump is not None else ast.dump(original_tree)
    ) == ast.dump(mutated_tree):
        return _Outcome(
            MutantStatus.INVALID,
            "mutation produced no semantic AST change",
            None,
            True,
        )
    # Reuse a verified all-passing baseline without starting pytest when
    # the *only* changed function is provably unobserved by every audited test.
    # This is a real execution saving beyond PR 4's per-module selection.
    if baseline_passed_nodes and _baseline_reusable_for_unobserved_function(
        root, spec.file, original_tree, mutated_tree, selection_baseline_nodes
    ):
        return _Outcome(
            MutantStatus.SURVIVED,
            "unchanged passing baseline reused; changed function is unobserved",
            {"passed": 0, "failed": 0, "error": 0, "skipped": 0},
            True,
            selected=True,
            reused_baseline_tests=len(baseline_passed_nodes),
        )
    workspace_path: Path | None = None
    cleaned = True
    try:
        with authorized_workspace_snapshot(
            root, max_bytes=snapshot_bytes, max_entries=snapshot_entries
        ) as (workspace, snapshot_capability):
            workspace_path = workspace
            target = workspace / spec.file
            if (
                target.is_symlink()
                or not target.is_file()
                or not target.resolve(strict=False).is_relative_to(workspace.resolve())
            ):
                return _Outcome(
                    MutantStatus.INVALID,
                    "target path was unavailable or unsafe in the snapshot",
                    None,
                    True,
                )
            with target.open("w", encoding="utf-8", newline="") as stream:
                stream.write(mutated)
            selected_args = mutation_args
            selected_nodes: tuple[str, ...] = ()
            fell_back = False
            fallback_reason = ""
            if selection_baseline_nodes:
                decision = select_mutation_tests(
                    workspace, spec.file, baseline_nodes=selection_baseline_nodes
                )
                if decision.optimized:
                    selected_nodes = decision.selected
                    selected_args = (*mutation_args, *selected_nodes)
                else:
                    fell_back = True
                    fallback_reason = "; ".join(decision.reasons)
            result = run_pytest(
                backend,
                workspace,
                args=selected_args,
                budget=run_budget,
                trusted_local=trusted_local,
                python_executable=python_executable,
                isolated_pytest=bool(selection_baseline_nodes),
                snapshot_source=True,
                snapshot_capability=snapshot_capability,
            )
            # An incomplete or unexpected selected collection is not evidence of
            # mutant failure. Rerun the full suite in the same snapshot.
            if selected_nodes and (
                not result.report_complete
                or result.execution.outcome
                not in (ExecutionOutcome.SUCCESS, ExecutionOutcome.FAILED)
                or len(result.tests) != len(selected_nodes)
                or {test.nodeid for test in result.tests} != set(selected_nodes)
            ):
                result = run_pytest(
                    backend,
                    workspace,
                    args=mutation_args,
                    budget=run_budget,
                    trusted_local=trusted_local,
                    python_executable=python_executable,
                    isolated_pytest=True,
                    snapshot_source=True,
                    snapshot_capability=snapshot_capability,
                )
                selected_nodes = ()
                fell_back = True
                fallback_reason = (
                    "selected pytest collection was incomplete or unexpected"
                )
            counts = result.counts
            failing_ids = tuple(
                test.nodeid
                for test in result.tests
                if test.outcome in ("failed", "error")
            )
            status, detail, test_counts = _classify_pytest_result(
                result.execution,
                result.report_complete,
                result.error,
                counts=counts,
                failing_ids=failing_ids,
            )
            # Only reuse results from a verified all-passing isolated baseline.
            # Reused tests are not counted as executed; they remain explicitly
            # separate from the actual pytest result and mutation classification.
            reused_count = 0
            if selected_nodes and result.report_complete:
                excluded = baseline_passed_nodes.difference(selected_nodes)
                if (
                    set(selection_baseline_nodes) == baseline_passed_nodes
                    and all(test.outcome == "passed" for test in result.tests)
                    and set(selected_nodes) == {test.nodeid for test in result.tests}
                ):
                    reused_count = len(excluded)
                elif (
                    set(selection_baseline_nodes) == baseline_passed_nodes
                    and set(selected_nodes) == {test.nodeid for test in result.tests}
                    and result.execution.outcome
                    in (ExecutionOutcome.SUCCESS, ExecutionOutcome.FAILED)
                ):
                    # A selected failure still kills the mutant; excluded tests
                    # have unchanged passing baseline results under the audit.
                    reused_count = len(excluded)
            outcome = _Outcome(
                status,
                detail[:500],
                test_counts,
                True,
                selected=bool(selected_nodes),
                fell_back=fell_back,
                fallback_reason=fallback_reason,
                reused_baseline_tests=reused_count,
            )
    except (SnapshotError, OSError, ValueError) as exc:
        outcome = _Outcome(
            MutantStatus.EXECUTION_ERROR,
            f"{type(exc).__name__}: {exc}"[:500],
            None,
            cleaned,
        )
    if workspace_path is not None and workspace_path.exists():
        cleaned = False
        outcome = replace(outcome, cleaned=False)
    return outcome


def run_mutation(
    backend: ExecutionBackend,
    root: Path,
    *,
    files: tuple[str, ...] | None = None,
    max_mutants: int = 25,
    max_per_file: int = 10,
    max_files: int = _DEFAULT_MAX_FILES,
    timeout_seconds: float = 60.0,
    trusted_local: bool = False,
    python_executable: str = "python",
    baseline_args: tuple[str, ...] = ("-q",),
    budget: ExecutionBudget | None = None,
    extra_args: tuple[str, ...] = (),
    select_tests: bool = False,
    workers: int = 1,
) -> MutationReport:
    """Run bounded mutation testing in disposable snapshots; never edits source."""
    resolved = validate_root(root)
    if backend.name == "local" and not trusted_local:
        raise ValueError(
            "Local execution requires explicit --trust-local authorization"
        )
    if max_mutants < 1 or max_per_file < 1 or max_files < 1:
        raise ValueError("Mutation budgets must be positive")
    if type(workers) is not int or not 1 <= workers <= _MAX_WORKERS:
        raise ValueError("workers must be an integer between 1 and 16")
    if timeout_seconds <= 0:
        raise ValueError("Mutation timeout must be positive")
    if any("\x00" in arg for arg in (*baseline_args, *extra_args)):
        raise ValueError("Invalid pytest argument")
    run_budget = replace(
        budget or ExecutionBudget(),
        timeout_seconds=timeout_seconds,
        max_output_bytes=(budget or ExecutionBudget()).max_output_bytes,
    )
    snapshot_bytes = (budget or ExecutionBudget()).max_snapshot_bytes
    snapshot_entries = (budget or ExecutionBudget()).max_snapshot_entries
    mutation_args = (*baseline_args, *extra_args)
    targets = _target_files(resolved, files)
    # Mutation selection is opt-in and limited to audited pure-test projects.
    # Never infer safety from coverage, backend names, or user-supplied pytest flags.
    selection_requested = (
        select_tests
        and isinstance(backend, LocalBackend)
        and type(backend) is LocalBackend
        and trusted_local
        and not extra_args
        and baseline_args
        in (
            ("-q",),
            ("-q", "-p", "no:cacheprovider"),
            ("-q", "-p", "no:cacheprovider", "-o", "pythonpath=src"),
        )
        and bool(targets)
        and all(path.startswith("src/") for path in targets)
    )
    isolation_args = (
        (
            "-p",
            "no:cacheprovider",
            "--noconftest",
            "-o",
            "addopts=",
            "-o",
            "pythonpath=",
        )
        if selection_requested
        else ()
    )
    # The audit is necessary before opting into isolated pytest execution.
    # A per-mutant re-audit below can still force a full-suite fallback.
    if selection_requested:
        from catch.selection.contract import audit_pure_test_contract
        from catch.selection.mutation import _workspace_is_restricted

        selection_requested = (
            _workspace_is_restricted(resolved)
            and audit_pure_test_contract(resolved).eligible
        )
    if not selection_requested:
        isolation_args = ()
    if len(targets) > max_files:
        targets = targets[:max_files]
    before = {path: _file_digest(resolved / path) for path in targets}
    sources: dict[str, str] = {}
    collected: list[MutantSpec] = []
    truncated_sites = 0
    unsupported_constructs = 0
    for relative in targets:
        if len(collected) >= _MAX_COLLECTED_SITES:
            truncated_sites += 1
            continue
        try:
            text = _read_source(resolved, relative, MAX_SOURCE_BYTES)
            specs, truncated, unsupported = collect_mutants_incrementally(
                text,
                relative,
                max_sites=min(
                    max_per_file * 4 + 20, _MAX_COLLECTED_SITES - len(collected)
                ),
            )
        except (ForgeError, ValueError):
            truncated_sites += 1
            continue
        unsupported_constructs += unsupported
        if truncated:
            truncated_sites += 1
        sources[relative] = text
        collected.extend(specs[:max_per_file])
    selection_reasons: list[str] = []
    if select_tests and not selection_requested:
        selection_reasons.append("project or pytest options not eligible for selection")

    def run_baseline(*, isolated: bool) -> Any:
        return run_pytest(
            backend,
            resolved,
            args=(*mutation_args, *isolation_args) if isolated else mutation_args,
            budget=run_budget,
            trusted_local=trusted_local,
            python_executable=python_executable,
            isolated_pytest=isolated,
        )

    def is_passing_baseline(result: Any) -> bool:
        counts = result.counts
        return (
            result.report_complete
            and result.execution.outcome is ExecutionOutcome.SUCCESS
            and counts.get("failed", 0) == 0
            and counts.get("error", 0) == 0
            and counts.get("passed", 0)
            + counts.get("skipped", 0)
            + counts.get("xfail", 0)
            + counts.get("xpass", 0)
            > 0
        )

    baseline_result = run_baseline(isolated=selection_requested)
    selection_baseline_nodes: tuple[str, ...] = ()
    baseline_passed_nodes: frozenset[str] = frozenset()
    if selection_requested:
        isolated_valid = is_passing_baseline(baseline_result)
        if isolated_valid:
            from catch.selection.contract import audit_pure_test_contract

            nodes = tuple(test.nodeid for test in baseline_result.tests)
            audited = {
                node for node, _ in audit_pure_test_contract(resolved).test_sources
            }
            isolated_valid = (
                bool(nodes)
                and all(test.outcome == "passed" for test in baseline_result.tests)
                and len(nodes) == len(set(nodes))
                and set(nodes) == audited
            )
            if isolated_valid:
                selection_baseline_nodes = nodes
                baseline_passed_nodes = frozenset(nodes)
        if not isolated_valid:
            # The isolated baseline is not proof of correctness. Run the
            # ordinary baseline and all mutants with original pytest settings.
            selection_reasons.append(
                "isolated baseline failed or did not match audited collection"
            )
            baseline_result = run_baseline(isolated=False)
            selection_requested = False

    baseline_counts = baseline_result.counts
    baseline_ok = is_passing_baseline(baseline_result)
    baseline_payload: dict[str, Any] = {
        "outcome": baseline_result.execution.outcome.value,
        "report_complete": baseline_result.report_complete,
        "counts": baseline_counts,
        "error": baseline_result.error,
    }
    if not baseline_ok:
        return MutationReport(
            backend=backend.name,
            files=targets,
            baseline_ok=False,
            baseline=baseline_payload,
            counts={status.value: 0 for status in MutantStatus},
            score=None,
            results=(),
            error=(
                f"Mutation baseline timed out after {timeout_seconds:g} seconds;"
                " increase the timeout with --timeout."
                if baseline_result.execution.outcome is ExecutionOutcome.TIMEOUT
                else "Baseline test run must pass completely before mutation testing"
            ),
            total_collected=len(collected),
            truncated_sites=truncated_sites,
            original_preserved=True,
            unsupported_constructs=unsupported_constructs,
            max_mutants=max_mutants,
            max_per_file=max_per_file,
            timeout_seconds=timeout_seconds,
            workers=workers,
            selection_mode="fallback" if select_tests else "full",
            selection_reasons=tuple(selection_reasons),
        )
    original_trees: dict[str, ast.AST] = {}
    original_ast_dumps: dict[str, str] = {}
    evaluated = collected[:max_mutants]
    skipped_after_budget = collected[max_mutants:]
    results: list[MutantResult] = []
    workspace_cleaned = True
    selected_mutants = 0
    fallback_mutants = 0
    reused_baseline_tests = 0
    # Parse each original module once on the coordinator thread. Mutations
    # deepcopy the cached AST; worker threads never modify shared AST objects.
    for spec in evaluated:
        if spec.file not in original_trees:
            with contextlib.suppress(
                SyntaxError, ValueError, TypeError, RecursionError
            ):
                tree = ast.parse(sources[spec.file], filename=spec.file)
                original_trees[spec.file] = tree
                original_ast_dumps[spec.file] = ast.dump(tree)

    def evaluate(spec: MutantSpec) -> _Outcome:
        return _evaluate_mutant(
            backend,
            resolved,
            spec,
            sources[spec.file],
            original_tree=original_trees.get(spec.file),
            original_ast_dump=original_ast_dumps.get(spec.file),
            run_budget=run_budget,
            trusted_local=trusted_local,
            python_executable=python_executable,
            mutation_args=(*mutation_args, *isolation_args)
            if selection_baseline_nodes
            else mutation_args,
            selection_baseline_nodes=selection_baseline_nodes,
            baseline_passed_nodes=baseline_passed_nodes,
            snapshot_bytes=snapshot_bytes,
            snapshot_entries=snapshot_entries,
        )

    def record(spec: MutantSpec, outcome: _Outcome) -> None:
        nonlocal workspace_cleaned, selected_mutants, fallback_mutants
        nonlocal reused_baseline_tests
        workspace_cleaned = workspace_cleaned and outcome.cleaned
        selected_mutants += int(outcome.selected)
        fallback_mutants += int(outcome.fell_back)
        reused_baseline_tests += outcome.reused_baseline_tests
        if outcome.fallback_reason:
            selection_reasons.append(outcome.fallback_reason)
        results.append(
            _result_for(
                spec,
                outcome.status,
                outcome.detail,
                outcome.tests,
                outcome.reused_baseline_tests,
            )
        )

    if workers == 1:
        for spec in evaluated:
            record(spec, evaluate(spec))
    else:
        # Replenish completed slots immediately, even if an earlier candidate
        # is slow. Only `workers` futures may be outstanding at any moment.
        # Results are recorded by original candidate index, not completion order.
        completed: dict[int, _Outcome] = {}
        candidate_iter = enumerate(evaluated)
        with ThreadPoolExecutor(
            max_workers=workers, thread_name_prefix="catch-mutant"
        ) as pool:
            pending: dict[Future[_Outcome], int] = {}

            def submit_next() -> bool:
                try:
                    index, spec = next(candidate_iter)
                except StopIteration:
                    return False
                pending[pool.submit(evaluate, spec)] = index
                return True

            for _ in range(min(workers, len(evaluated))):
                submit_next()
            try:
                while pending:
                    finished, _ = wait(tuple(pending), return_when=FIRST_COMPLETED)
                    for future in finished:
                        index = pending.pop(future)
                        completed[index] = future.result()
                    for _ in finished:
                        submit_next()
            except BaseException:
                # Running tasks finish inside the executor context so their
                # snapshot context managers can release temporary workspaces.
                # Do not start additional mutants after a worker failure.
                for future in pending:
                    future.cancel()
                raise
        for index, spec in enumerate(evaluated):
            record(spec, completed[index])
    for spec in skipped_after_budget[:_MAX_SKIPPED_RECORDS]:
        results.append(
            _result_for(
                spec,
                MutantStatus.SKIPPED,
                "not evaluated because max_mutants budget was reached",
            )
        )
    shown_skipped = min(len(skipped_after_budget), _MAX_SKIPPED_RECORDS)
    skipped_beyond_report = max(0, len(skipped_after_budget) - shown_skipped)
    counts = {status.value: 0 for status in MutantStatus}
    for item in results:
        counts[item.status.value] += 1
    denominator = (
        counts[MutantStatus.KILLED.value] + counts[MutantStatus.SURVIVED.value]
    )
    score = (
        round(100.0 * counts[MutantStatus.KILLED.value] / denominator, 2)
        if denominator
        else None
    )
    after = {path: _file_digest(resolved / path) for path in targets}
    preserved = before == after
    return MutationReport(
        backend=backend.name,
        files=targets,
        baseline_ok=True,
        baseline=baseline_payload,
        counts=counts,
        score=score,
        results=tuple(results),
        total_collected=len(collected),
        truncated_sites=truncated_sites,
        skipped_budget=skipped_beyond_report,
        original_preserved=preserved,
        workspace_cleaned=workspace_cleaned,
        unsupported_constructs=unsupported_constructs,
        max_mutants=max_mutants,
        max_per_file=max_per_file,
        timeout_seconds=timeout_seconds,
        workers=workers,
        selection_mode=(
            "optimized" if selected_mutants else "fallback" if select_tests else "full"
        ),
        selected_mutants=selected_mutants,
        fallback_mutants=fallback_mutants,
        selection_reasons=tuple(sorted(set(selection_reasons))),
        reused_baseline_tests=reused_baseline_tests,
    )
