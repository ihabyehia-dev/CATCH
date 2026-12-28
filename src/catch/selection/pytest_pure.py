"""Opt-in real pytest execution for the audited literal-only micro-domain.

Not a general pytest optimization or a security sandbox. Unknown inputs fail
closed; pytest runs in a fresh interpreter with third-party plugin autoload off.
"""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from catch.lens.discovery import validate_root
from catch.runtime.backends._support import controlled_environment
from catch.runtime.backends.base import ExecutionBackend
from catch.runtime.enums import ExecutionOutcome
from catch.runtime.models import ExecutionBudget, ExecutionRequest
from catch.selection.pure import run_pure_selection


@dataclass(frozen=True)
class PytestPureResult:
    status: str
    selected: tuple[str, ...]
    excluded: tuple[str, ...]
    returncode: int | None
    stdout: str
    stderr: str
    reasons: tuple[str, ...]


def run_pure_pytest(
    root: Path,
    *,
    base: str | None = None,
    optimized: bool = True,
    timeout: float = 60.0,
    python: str | None = None,
    backend: ExecutionBackend | None = None,
) -> PytestPureResult:
    """Run *real pytest* only when every file satisfies the pure-test audit.

    The AST evaluator is used only to establish eligibility and selection,
    never to substitute for pytest execution. No fallback is executed here:
    the caller must explicitly run the full normal pytest suite on rejection.
    """
    root = validate_root(root)
    decision = run_pure_selection(root, base=base, optimized=optimized)
    if decision.status == "fallback":
        return PytestPureResult("fallback", (), (), None, "", "", decision.reasons)
    if optimized and decision.excluded:
        # The literal-only contract permits checking all assertions without
        # importing project code. Never hide an already-failing excluded test.
        # This is a proof specific to the restricted micro-domain, not a
        # general guarantee about pytest fixtures, plugins, or side effects.
        full_decision = run_pure_selection(root, base=base, optimized=False)
        if full_decision.status != "full":
            return PytestPureResult(
                "fallback", (), (), None, "", "", full_decision.reasons
            )
        excluded_failures = set(full_decision.failed).intersection(decision.excluded)
        if excluded_failures:
            return PytestPureResult(
                "fallback",
                (),
                (),
                None,
                "",
                "",
                ("Excluded tests fail the audited literal contract",),
            )
    if not (0 < timeout <= 600):
        return PytestPureResult("fallback", (), (), None, "", "", ("Invalid timeout",))
    # Audit does not authorize execution in an untrusted repository. This
    # command is an explicitly trusted-local developer workflow.
    env = controlled_environment(
        overrides={
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPATH": str(root / "src"),
            "PYTHONIOENCODING": "utf-8",
        }
    )
    command = [
        python or sys.executable,
        "-m",
        "pytest",
        "-q",
        "-p",
        "no:cacheprovider",
        "--noconftest",
        "--confcutdir",
        str(root),
        "-o",
        "addopts=",
        "-o",
        "pythonpath=",
        *decision.selected,
    ]
    if backend is not None:
        # The audited command is executed by the Phase 3 runtime, inheriting
        # its process-tree termination, output budgets and explicit trust gate.
        execution = backend.execute(
            ExecutionRequest(
                root=root,
                argv=tuple(command),
                budget=ExecutionBudget(timeout_seconds=timeout),
                trusted_local=True,
                isolated_pytest=True,
            )
        )
        if (
            execution.outcome not in (ExecutionOutcome.SUCCESS, ExecutionOutcome.FAILED)
            or execution.output_truncated
            or execution.exit_code not in (0, 1)
        ):
            return PytestPureResult(
                "execution_error",
                decision.selected,
                decision.excluded,
                None,
                execution.stdout,
                execution.stderr,
                (f"{execution.outcome.value}: pytest exit code {execution.exit_code}",),
            )
        return PytestPureResult(
            "optimized" if optimized else "full",
            decision.selected,
            decision.excluded,
            execution.exit_code,
            execution.stdout,
            execution.stderr,
            (),
        )
    try:
        completed = subprocess.run(
            command,
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return PytestPureResult(
            "execution_error",
            decision.selected,
            decision.excluded,
            None,
            "",
            "",
            (type(exc).__name__,),
        )
    if completed.returncode not in (0, 1):
        return PytestPureResult(
            "execution_error",
            decision.selected,
            decision.excluded,
            None,
            completed.stdout[-16000:],
            completed.stderr[-16000:],
            (f"pytest exit code {completed.returncode}",),
        )
    return PytestPureResult(
        "optimized" if optimized else "full",
        decision.selected,
        decision.excluded,
        completed.returncode,
        completed.stdout[-16000:],
        completed.stderr[-16000:],
        (),
    )
