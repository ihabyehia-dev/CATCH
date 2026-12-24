# Phase 4 consolidated acceptance report (2026-12-24)

## Scope and safety decision

Only the explicit audited literal-only micro-domain may exclude tests. General pytest projects with dynamic imports, fixtures, plugins, hooks, parametrization, configuration, nested dependencies or unsupported files must fail closed and use the ordinary full execution path. The release gate adds seven explicit fail-closed tests. This is **not** a proof of safe general-purpose impact analysis.

## Execution review

Phase 3 LocalBackend handles the opt-in real-pytest execution with explicit trusted-local authorization, process handling, timeout, output limits, and restricted environment. The separate legacy subprocess path remains available for direct Python API callers; it is not a sandbox. Pytest exit codes other than 0 and 1, truncated output, and missing exit codes are execution errors. Docker/Linux isolation and cross-platform process enforcement have not been verified in this environment. Do not claim them as verified.

## Benchmarks

See phase-4-benchmark-results.json. Three alternating warm-cache trials per mode, real pytest through LocalBackend, including analysis and startup. 12 tests: 0.894x speedup (slower); 48: 1.258x; 120: 1.174x. Synthetic literal-only suites only, not real application projects. No general-purpose speedup claim is supported. Cold-cache not measured.

## Verification and release status

User's prior Windows checkpoint: 351 passed, 16 skipped; latest patch's Windows Ruff/Mypy output not supplied. This consolidated package adds seven release-gate tests and benchmark evidence. Seven new tests passed locally. Full local regression exceeded the execution window, so it must be rerun on Windows along with Ruff and Mypy after installation. Docker/Linux checks remain unavailable.

**Decision:** restricted experimental Phase 4 candidate only. Not a general-purpose production-ready optimizer and not authorized for merge until final Windows checks and project acceptance. No commits/pushes/merges performed.
