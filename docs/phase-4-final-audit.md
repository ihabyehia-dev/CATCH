# Phase 4 final audit and release gate

## Scope

The only test-excluding path is the explicitly opt-in, audited literal-only micro-domain. Ordinary pytest projects fail closed to full execution. This is not a general pytest test-impact optimizer.

## Findings and correction

The backend previously accepted any completed nonzero exit code as a pytest test failure. Pytest exit codes 2 (interrupted), 3 (internal error), 4 (usage error), and 5 (no tests collected) must not be represented as a normal completed test run. The audited backend and legacy subprocess paths now accept only 0 (success) and 1 (tests failed), treating other codes as execution_error. Seven regression cases cover the backend path.

## Unresolved acceptance gates

- General-purpose dynamic pytest independence is not proven; optimization remains restricted.
- Windows full regression, Ruff and Mypy must run after applying this patch.
- Docker/Linux and cross-platform resource enforcement remain unverified here.
- Two-trial tiny synthetic benchmarks are insufficient to establish useful speedups.
- No general-purpose performance claim or production merge approval is justified.

## Safe release decision

Release only as a restricted opt-in experiment, not a general-purpose Phase 4 optimizer. No Git operations are part of this patch.
