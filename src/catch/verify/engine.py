"""Unified, deterministic CATCH verification orchestration."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from catch.intelligence.provider import ProviderError
from catch.intelligence.tasks import AITask, run_ai_task
from catch.lens import analyze_repository
from catch.lens.discovery import validate_root
from catch.lens.models import SourceKind
from catch.mutator.engine import run_mutation
from catch.runtime.backends.base import ExecutionBackend
from catch.runtime.enums import ExecutionOutcome
from catch.runtime.models import ExecutionBudget
from catch.scope.coverage import CoverageResult, run_coverage
from catch.selection import intelligent_select
from catch.sentinel.diagnostics import (
    DiagnosticReport,
    ingest_coverage_result,
    ingest_pytest_result,
)
from catch.testing.pytest_adapter import PytestResult, TestCase, run_pytest
from catch.verify.models import (
    GateOutcome,
    OverallStatus,
    StageResult,
    StageStatus,
    VerificationReport,
    VerifyOptions,
)

_INFRA_OUTCOMES = frozenset(
    {
        ExecutionOutcome.INFRASTRUCTURE_FAILURE,
        ExecutionOutcome.BACKEND_UNAVAILABLE,
        ExecutionOutcome.POLICY_VIOLATION,
        ExecutionOutcome.RESOURCE_EXHAUSTED,
        ExecutionOutcome.CANCELLED,
    }
)


@dataclass(frozen=True)
class _RunEvidence:
    stage_status: StageStatus
    summary: str
    counts: dict[str, int]
    collection_errors: int
    data: dict[str, Any]
    error: str
    diagnostics: DiagnosticReport | None
    coverage: CoverageResult | None


def _execution_data(result: PytestResult, counts: dict[str, int]) -> dict[str, Any]:
    return {
        "outcome": result.execution.outcome.value,
        "exit_code": result.execution.exit_code,
        "report_complete": result.report_complete,
        "error": result.error,
        "counts": dict(sorted(counts.items())),
    }


def _status_from_execution(
    execution_outcome: ExecutionOutcome,
    exit_code: int | None,
    report_complete: bool,
    error: str,
    counts: dict[str, int],
) -> tuple[StageStatus, str]:
    lowered = error.lower()
    if "not installed" in lowered:
        return (
            StageStatus.INFRASTRUCTURE_ERROR,
            "test dependency missing in environment",
        )
    if execution_outcome in _INFRA_OUTCOMES:
        return (
            StageStatus.INFRASTRUCTURE_ERROR,
            f"execution outcome: {execution_outcome.value}",
        )
    if execution_outcome is ExecutionOutcome.TIMEOUT:
        return StageStatus.FAILED, "test execution timed out"
    if not report_complete:
        return StageStatus.INCONCLUSIVE, "structured test report was incomplete"
    failed = counts.get("failed", 0)
    errors = counts.get("error", 0)
    if failed or errors:
        return (
            StageStatus.FAILED,
            f"{failed} failed and {errors} error records reported",
        )
    executed = (
        counts.get("passed", 0)
        + counts.get("skipped", 0)
        + counts.get("xfail", 0)
        + counts.get("xpass", 0)
    )
    if exit_code == 0:
        if executed > 0:
            return StageStatus.PASSED, (
                f"{counts.get('passed', 0)} passed, "
                f"{counts.get('skipped', 0)} skipped, "
                f"{counts.get('xfail', 0)} xfailed, "
                f"{counts.get('xpass', 0)} xpassed"
            )
        return StageStatus.INCONCLUSIVE, "no tests were collected or executed"
    if exit_code == 5 or executed == 0:
        return StageStatus.INCONCLUSIVE, "no tests were collected"
    return StageStatus.FAILED, f"pytest exited with code {exit_code}"


def _run_evidence(
    backend: ExecutionBackend,
    root: Path,
    options: VerifyOptions,
    args: tuple[str, ...],
    budget: ExecutionBudget,
) -> _RunEvidence:
    if options.enable_coverage:
        coverage = run_coverage(
            backend,
            root,
            source=options.source,
            args=args,
            budget=budget,
            trusted_local=options.trusted_local,
            python_executable=options.python_executable,
        )
        counts = dict.fromkeys(
            ("passed", "failed", "skipped", "error", "xfail", "xpass"), 0
        )
        tests: list[TestCase] = []
        collection_errors = 0
        for record in coverage.tests:
            outcome = record.get("outcome")
            nodeid = record.get("nodeid")
            if not isinstance(outcome, str) or outcome not in counts:
                continue
            counts[outcome] += 1
            if (
                outcome == "error"
                and isinstance(nodeid, str)
                and nodeid.startswith("collection:")
            ):
                collection_errors += 1
            if isinstance(nodeid, str):
                tests.append(
                    TestCase(
                        nodeid=nodeid,
                        outcome=outcome,
                        duration_seconds=0.0,
                        message=str(record.get("message", "")),
                    )
                )
        pytest_like = PytestResult(
            execution=coverage.execution,
            tests=tuple(tests),
            report_complete=coverage.report_complete,
            error=coverage.error,
        )
        status, summary = _status_from_execution(
            coverage.execution.outcome,
            coverage.execution.exit_code,
            coverage.report_complete,
            coverage.error,
            counts,
        )
        data = _execution_data(pytest_like, counts)
        data["coverage_collected"] = True
        diagnostics = ingest_coverage_result(coverage)
        return _RunEvidence(
            status,
            summary,
            counts,
            collection_errors,
            data,
            coverage.error,
            diagnostics,
            coverage,
        )
    result = run_pytest(
        backend,
        root,
        args=args,
        budget=budget,
        trusted_local=options.trusted_local,
        python_executable=options.python_executable,
    )
    counts = result.counts
    collection_errors = sum(
        1
        for test in result.tests
        if test.outcome == "error" and test.nodeid.startswith("collection:")
    )
    status, summary = _status_from_execution(
        result.execution.outcome,
        result.execution.exit_code,
        result.report_complete,
        result.error,
        counts,
    )
    return _RunEvidence(
        status,
        summary,
        counts,
        collection_errors,
        _execution_data(result, counts),
        result.error,
        ingest_pytest_result(result),
        None,
    )


def _coverage_data(coverage: CoverageResult) -> dict[str, Any]:
    return {
        "report_complete": coverage.report_complete,
        "error": coverage.error,
        "percent": coverage.percent,
        "sources": list(coverage.sources),
        "files": [item.to_dict() for item in coverage.files],
        "tests": list(coverage.tests),
        "test_files": {key: list(value) for key, value in coverage.test_files},
    }


def _compute_gates(
    stages: tuple[StageResult, ...],
    options: VerifyOptions,
    execution_enabled: bool,
) -> tuple[GateOutcome, ...]:
    gates: list[GateOutcome] = []
    stage_map = {stage.name: stage for stage in stages if stage.name != "ai"}
    if execution_enabled:
        execution = stage_map.get("execution")
        data = execution.data if execution is not None else {}
        counts = data.get("counts") if isinstance(data.get("counts"), dict) else None
        if (
            not isinstance(counts, dict)
            or execution is None
            or execution.status not in (StageStatus.PASSED, StageStatus.FAILED)
        ):
            gates.append(
                GateOutcome(
                    "test-failures",
                    False,
                    "execution evidence is missing or incomplete; cannot pass test gate",
                    None,
                    options.max_test_failures,
                )
            )
            gates.append(
                GateOutcome(
                    "collection-errors",
                    False,
                    "execution evidence is missing or incomplete; cannot pass collection gate",
                    None,
                    options.max_collection_errors,
                )
            )
        else:
            failed = counts.get("failed", 0)
            gates.append(
                GateOutcome(
                    "test-failures",
                    isinstance(failed, int) and failed <= options.max_test_failures,
                    f"observed {failed} failed test record(s); maximum {options.max_test_failures}",
                    failed,
                    options.max_test_failures,
                )
            )
            collection = data.get("collection_errors", 0)
            gates.append(
                GateOutcome(
                    "collection-errors",
                    isinstance(collection, int)
                    and collection <= options.max_collection_errors,
                    f"observed {collection} collection error(s); maximum {options.max_collection_errors}",
                    collection,
                    options.max_collection_errors,
                )
            )
    if options.min_coverage is not None:
        coverage_stage = stage_map.get("coverage")
        percent: float | None = None
        if coverage_stage is not None and coverage_stage.status is StageStatus.PASSED:
            value = coverage_stage.data.get("percent")
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                percent = float(value)
        passed = percent is not None and percent >= options.min_coverage
        gates.append(
            GateOutcome(
                "coverage",
                passed,
                (
                    f"observed coverage {percent}%; minimum {options.min_coverage}%"
                    if percent is not None
                    else "coverage evidence is missing; cannot pass coverage gate"
                ),
                percent,
                options.min_coverage,
            )
        )
    if options.min_mutation_score is not None:
        mutation_stage = stage_map.get("mutation")
        score: float | None = None
        if mutation_stage is not None and mutation_stage.status is StageStatus.PASSED:
            value = mutation_stage.data.get("score")
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                score = float(value)
        passed = score is not None and score >= options.min_mutation_score
        gates.append(
            GateOutcome(
                "mutation-score",
                passed,
                (
                    f"observed mutation score {score}%; minimum {options.min_mutation_score}%"
                    if score is not None
                    else "mutation score evidence is missing; cannot pass mutation gate"
                ),
                score,
                options.min_mutation_score,
            )
        )
    if options.fail_on_infrastructure:
        infra = [s.name for s in stages if s.status is StageStatus.INFRASTRUCTURE_ERROR]
        gates.append(
            GateOutcome(
                "infrastructure",
                not infra,
                "no infrastructure errors"
                if not infra
                else f"infrastructure errors: {', '.join(infra)}",
                infra,
                [],
            )
        )
    if options.require_complete:
        active = [stage for stage in stages if stage.name != "ai"]
        incomplete = [
            stage.name
            for stage in active
            if stage.status
            in (
                StageStatus.SKIPPED,
                StageStatus.INCONCLUSIVE,
                StageStatus.UNSUPPORTED,
                StageStatus.INFRASTRUCTURE_ERROR,
            )
        ]
        passed = bool(active) and not incomplete
        gates.append(
            GateOutcome(
                "completion",
                passed,
                (
                    "all enabled verification stages produced conclusive results"
                    if passed
                    else (
                        "no verification stages were enabled"
                        if not active
                        else f"incomplete stages: {', '.join(incomplete)}"
                    )
                ),
                incomplete,
                [],
            )
        )
    return tuple(gates)


def _overall(
    stages: tuple[StageResult, ...],
    gates: tuple[GateOutcome, ...],
    options: VerifyOptions,
) -> OverallStatus:
    active = [stage for stage in stages if stage.name != "ai"]
    if any(stage.status is StageStatus.INFRASTRUCTURE_ERROR for stage in active):
        return OverallStatus.INFRASTRUCTURE_ERROR
    if any(not gate.passed for gate in gates):
        if any(gate.name == "infrastructure" and not gate.passed for gate in gates):
            return OverallStatus.INFRASTRUCTURE_ERROR
        return OverallStatus.FAILED
    if any(stage.status is StageStatus.FAILED for stage in active):
        return OverallStatus.FAILED
    if any(
        stage.status
        in (StageStatus.INCONCLUSIVE, StageStatus.UNSUPPORTED, StageStatus.SKIPPED)
        for stage in active
    ):
        return OverallStatus.INCONCLUSIVE
    return OverallStatus.PASSED


def run_verification(
    backend: ExecutionBackend,
    root: Path,
    *,
    options: VerifyOptions | None = None,
) -> VerificationReport:
    """Run enabled verification stages with explicit dependencies and gates."""
    resolved = validate_root(root)
    opts = options or VerifyOptions()
    if backend.name == "local" and not opts.trusted_local:
        raise ValueError(
            "Local execution requires explicit --trust-local authorization"
        )
    budget = ExecutionBudget(
        timeout_seconds=opts.timeout_seconds,
        max_output_bytes=8_388_608,
    )
    stages: list[StageResult] = []
    by_name: dict[str, StageResult] = {}
    notes: list[str] = []

    def add(stage: StageResult) -> StageResult:
        stages.append(stage)
        by_name[stage.name] = stage
        return stage

    def dep_failed(*names: str) -> str | None:
        for name in names:
            stage = by_name.get(name)
            if stage is not None and stage.status is not StageStatus.PASSED:
                return f"dependency '{name}' has status {stage.status.value}"
        return None

    test_files: tuple[str, ...] = ()
    if opts.enable_analysis:
        try:
            if opts.precomputed_analysis is not None:
                analysis = opts.precomputed_analysis
            elif opts.discovery_options is not None:
                analysis = analyze_repository(resolved, options=opts.discovery_options)
            else:
                analysis = analyze_repository(resolved)
            diagnostics = analysis.statistics.diagnostics_total
            status = (
                StageStatus.PASSED
                if not analysis.has_diagnostics
                else StageStatus.FAILED
            )
            add(
                StageResult(
                    "analysis",
                    status,
                    f"{analysis.statistics.files_total} files, {diagnostics} diagnostics",
                    {
                        "statistics": analysis.statistics.to_dict(),
                        "diagnostics": diagnostics,
                        "skipped_paths": len(analysis.skipped_paths),
                        "test_files": sorted(
                            item.path
                            for item in analysis.files
                            if item.kind is SourceKind.TEST
                        ),
                    },
                )
            )
            raw_test_files = by_name["analysis"].data.get("test_files")
            if isinstance(raw_test_files, list):
                test_files = tuple(
                    item for item in raw_test_files if isinstance(item, str)
                )
        except (OSError, ValueError, RuntimeError) as exc:
            add(
                StageResult(
                    "analysis",
                    StageStatus.INFRASTRUCTURE_ERROR,
                    "static analysis failed to run",
                    error=f"{type(exc).__name__}: {exc}",
                )
            )
    if opts.enable_discovery:
        failed_dep = dep_failed("analysis") if opts.enable_analysis else None
        if failed_dep is not None:
            add(StageResult("discovery", StageStatus.SKIPPED, failed_dep))
        elif not opts.enable_analysis:
            add(
                StageResult(
                    "discovery",
                    StageStatus.SKIPPED,
                    "discovery requires the analysis stage",
                )
            )
        elif not test_files:
            add(
                StageResult(
                    "discovery",
                    StageStatus.INCONCLUSIVE,
                    "no test files were discovered by Lens naming rules",
                    {"test_files": []},
                )
            )
        else:
            add(
                StageResult(
                    "discovery",
                    StageStatus.PASSED,
                    f"{len(test_files)} test file(s) discovered",
                    {"test_files": list(test_files)},
                )
            )

    selected_nodes: tuple[str, ...] = ()
    if opts.enable_selection:
        failed_dep = dep_failed("discovery") if opts.enable_discovery else None
        if failed_dep is not None:
            add(StageResult("selection", StageStatus.SKIPPED, failed_dep))
        else:
            try:
                decision = intelligent_select(
                    resolved,
                    base=opts.base,
                    mode=opts.selection_mode,
                    evidence_path=opts.evidence_path,
                )
                error = decision.selection.error
                lowered = error.lower()
                if error and (
                    "git command failed" in lowered or "git unavailable" in lowered
                ):
                    selection_status = StageStatus.INFRASTRUCTURE_ERROR
                elif error:
                    selection_status = StageStatus.FAILED
                else:
                    selection_status = StageStatus.PASSED
                add(
                    StageResult(
                        "selection",
                        selection_status,
                        (
                            f"evidence={decision.evidence_status}; "
                            f"selected={len(decision.selected_nodes)}"
                        ),
                        {
                            "decision": decision.to_dict(),
                            "evidence_status": decision.evidence_status,
                        },
                        error,
                    )
                )
                if decision.evidence_status == "valid" and not error:
                    selected_nodes = decision.selected_nodes
            except (OSError, ValueError, RuntimeError) as exc:
                add(
                    StageResult(
                        "selection",
                        StageStatus.FAILED,
                        "test selection failed",
                        error=f"{type(exc).__name__}: {exc}",
                    )
                )

    if opts.enable_generated_tests:
        if not opts.generated_tests:
            add(
                StageResult(
                    "generated-tests",
                    StageStatus.SKIPPED,
                    "no generated test files were supplied",
                )
            )
        else:
            missing = [
                path
                for path in opts.generated_tests
                if not (resolved / path).is_file() or (resolved / path).is_symlink()
            ]
            if missing:
                add(
                    StageResult(
                        "generated-tests",
                        StageStatus.FAILED,
                        "generated test file(s) missing",
                        {"missing": missing},
                    )
                )
            else:
                gen_args = ("-q", *opts.pytest_args, *opts.generated_tests)
                gen_result = run_pytest(
                    backend,
                    resolved,
                    args=gen_args,
                    budget=budget,
                    trusted_local=opts.trusted_local,
                    python_executable=opts.python_executable,
                )
                gen_counts = gen_result.counts
                gen_status, gen_summary = _status_from_execution(
                    gen_result.execution.outcome,
                    gen_result.execution.exit_code,
                    gen_result.report_complete,
                    gen_result.error,
                    gen_counts,
                )
                add(
                    StageResult(
                        "generated-tests",
                        gen_status,
                        f"generated tests: {gen_summary}",
                        {
                            **_execution_data(gen_result, gen_counts),
                            "files": list(opts.generated_tests),
                        },
                        gen_result.error,
                    )
                )

    execution_evidence: _RunEvidence | None = None
    if opts.enable_execution:
        failed_dep = None
        if opts.enable_analysis:
            failed_dep = dep_failed("analysis")
        if failed_dep is None and opts.enable_discovery:
            discovery_stage = by_name.get("discovery")
            if (
                discovery_stage is not None
                and discovery_stage.status is not StageStatus.PASSED
            ):
                failed_dep = (
                    f"dependency 'discovery' has status {discovery_stage.status.value}"
                )
        if failed_dep is not None:
            add(StageResult("execution", StageStatus.SKIPPED, failed_dep))
        else:
            exec_args = ("-q", *selected_nodes, *opts.pytest_args)
            try:
                evidence = _run_evidence(backend, resolved, opts, exec_args, budget)
                execution_evidence = evidence
                data = dict(evidence.data)
                data["collection_errors"] = evidence.collection_errors
                add(
                    StageResult(
                        "execution",
                        evidence.stage_status,
                        evidence.summary,
                        data,
                        evidence.error,
                    )
                )
            except (OSError, ValueError, RuntimeError) as exc:
                add(
                    StageResult(
                        "execution",
                        StageStatus.INFRASTRUCTURE_ERROR,
                        "execution failed to run",
                        error=f"{type(exc).__name__}: {exc}",
                    )
                )

    if opts.enable_diagnostics:
        if execution_evidence is None:
            add(
                StageResult(
                    "diagnostics",
                    StageStatus.SKIPPED,
                    "diagnostics require execution evidence",
                )
            )
        else:
            diagnostic = execution_evidence.diagnostics
            if diagnostic is None:
                add(
                    StageResult(
                        "diagnostics",
                        StageStatus.INCONCLUSIVE,
                        "no diagnostic report available",
                    )
                )
            else:
                diag_ok = (
                    diagnostic.report_complete
                    and not diagnostic.has_infrastructure_error
                    and diagnostic.execution_outcome != ExecutionOutcome.TIMEOUT.value
                )
                add(
                    StageResult(
                        "diagnostics",
                        StageStatus.PASSED if diag_ok else StageStatus.INCONCLUSIVE,
                        f"{len(diagnostic.items)} diagnostic item(s) in "
                        f"{len(diagnostic.groups)} group(s)",
                        {"report": diagnostic.to_dict()},
                    )
                )

    if opts.enable_coverage:
        if execution_evidence is None or execution_evidence.coverage is None:
            add(
                StageResult(
                    "coverage",
                    StageStatus.SKIPPED,
                    "coverage requires an instrumented execution run",
                )
            )
        else:
            coverage = execution_evidence.coverage
            if coverage.report_complete:
                add(
                    StageResult(
                        "coverage",
                        StageStatus.PASSED,
                        f"line coverage {coverage.percent}%",
                        _coverage_data(coverage),
                    )
                )
            else:
                lowered = coverage.error.lower()
                status = (
                    StageStatus.INFRASTRUCTURE_ERROR
                    if "not installed" in lowered
                    else StageStatus.INCONCLUSIVE
                )
                add(
                    StageResult(
                        "coverage",
                        status,
                        "coverage report is incomplete",
                        _coverage_data(coverage),
                        coverage.error,
                    )
                )

    if opts.enable_mutation:
        execution_stage = by_name.get("execution")
        failed_dep = (
            dep_failed("execution") if opts.enable_execution else "execution disabled"
        )
        if failed_dep is not None or execution_stage is None:
            add(
                StageResult(
                    "mutation",
                    StageStatus.SKIPPED,
                    failed_dep or "mutation requires passing baseline execution",
                )
            )
        else:
            try:
                mutation = run_mutation(
                    backend,
                    resolved,
                    max_mutants=opts.mutation_max_mutants,
                    max_per_file=opts.mutation_max_per_file,
                    max_files=opts.mutation_max_files,
                    files=opts.mutation_files,
                    timeout_seconds=opts.mutation_timeout_seconds,
                    trusted_local=opts.trusted_local,
                    python_executable=opts.python_executable,
                    baseline_args=("-q",),
                    extra_args=opts.pytest_args,
                    budget=ExecutionBudget(
                        timeout_seconds=opts.mutation_timeout_seconds,
                        max_output_bytes=8_388_608,
                    ),
                )
                if mutation.error or not mutation.baseline_ok:
                    status = StageStatus.FAILED
                    summary = mutation.error or "mutation baseline failed"
                elif not mutation.original_preserved or not mutation.workspace_cleaned:
                    status = StageStatus.FAILED
                    summary = "mutation safety invariant failed"
                elif mutation.score is None:
                    status = StageStatus.INCONCLUSIVE
                    summary = "no evaluable mutants were produced"
                else:
                    status = StageStatus.PASSED
                    summary = (
                        f"mutation score {mutation.score}% "
                        f"({mutation.counts.get('killed', 0)} killed, "
                        f"{mutation.counts.get('survived', 0)} survived)"
                    )
                add(
                    StageResult(
                        "mutation",
                        status,
                        summary,
                        mutation.to_dict(),
                        mutation.error,
                    )
                )
            except (OSError, ValueError, RuntimeError) as exc:
                add(
                    StageResult(
                        "mutation",
                        StageStatus.INFRASTRUCTURE_ERROR,
                        "mutation testing failed to run",
                        error=f"{type(exc).__name__}: {exc}",
                    )
                )

    gates = _compute_gates(tuple(stages), opts, opts.enable_execution)
    if opts.enable_ai:
        if opts.ai_provider is None:
            add(
                StageResult(
                    "ai",
                    StageStatus.UNSUPPORTED,
                    "AI interpretation requested but no provider is configured",
                )
            )
        else:
            context = {
                "overall_before_ai": _overall(tuple(stages), gates, opts).value,
                "stages": [
                    {
                        "name": stage.name,
                        "status": stage.status.value,
                        "summary": stage.summary,
                    }
                    for stage in stages
                ],
                "gates": [gate.to_dict() for gate in gates],
            }
            try:
                suggestion = run_ai_task(
                    AITask.INTERPRET_VERIFICATION,
                    opts.ai_provider,
                    context=json.dumps(context, sort_keys=True),
                    transmit_source=False,
                    timeout_seconds=opts.ai_timeout_seconds,
                )
                add(
                    StageResult(
                        "ai",
                        StageStatus.PASSED,
                        "advisory AI interpretation produced (unverified)",
                        suggestion.to_dict(),
                    )
                )
            except (ProviderError, ValueError) as exc:
                add(
                    StageResult(
                        "ai",
                        StageStatus.UNSUPPORTED,
                        "AI interpretation unavailable",
                        error=f"{type(exc).__name__}: {exc}",
                    )
                )
    overall = _overall(tuple(stages), gates, opts)
    notes.append(
        "AI stages are advisory, unverified suggestions and never affect overall status."
    )
    return VerificationReport(
        root=".",
        backend=backend.name,
        overall=overall,
        stages=tuple(stages),
        gates=gates,
        notes=tuple(notes),
    )
