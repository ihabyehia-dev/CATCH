# Phase 4 implementation and verification status

This code continues the prior foundation and evidence checkpoints. It adds a
stable fingerprint for test/configuration inputs, atomic evidence writes,
coverage-informed optimized selection, selected node-ID execution through the
Phase 3 pipeline, recorded per-test duration estimates, and `catch select-record`.

## Baseline workflow

1. On a trusted checkout with a passing full suite, run
   `catch select-record . --output ../catch-evidence.json --backend docker`.
2. Modify a normal Python source file under `src/`.
3. Run `catch select . --mode optimized --evidence ../catch-evidence.json`.
4. Run `catch select-run . --mode optimized --evidence ../catch-evidence.json`.

The evidence file must be outside the repository. Tests, fixtures, config, or
non-`src` source edits invalidate evidence. The conservative mode executes the
full suite. Optimized mode can exclude nodes only with passing per-test evidence,
static analysis without unresolved imports or diagnostics, source-only edits,
and nonempty test coverage contexts. A complete absence of selected nodes
triggers full-suite fallback. Estimates use recorded pytest test durations and
are not wall-clock measurements.

## Security and limitations

Python dynamic behavior, runtime imports, plugins, monkeypatching, generated
code, subprocesses, and environment-dependent behavior can defeat static and
observed coverage relationships. Therefore optimized mode does **not** prove
unaffected tests are safe to exclude. Use a full suite before release.

Evidence is not authenticated and must be treated as trusted local test-history
input. Docker backend security is delegated to the existing Phase 3 runtime.
Local execution requires `--trust-local`. No runtime dependency installation is
performed.

## Validation status

The 11 prior selection/evidence tests passed. Two new evidence tests passed.
A complete suite run was attempted but timed out in this environment; the first
initial failure was due to the package not being installed for isolated CLI
subprocess tests. Editable installation subsequently succeeded. Ruff and Mypy
are unavailable here; real Docker was not available. This change is NOT
merge-ready without Windows and CI verification and stronger selection tests.
