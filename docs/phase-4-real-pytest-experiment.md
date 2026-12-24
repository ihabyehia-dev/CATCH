# Phase 4 real-pytest experiment (NOT merge-ready)

`catch pure-pytest-run PATH --trust-local` is an opt-in real pytest subprocess
for the extremely restricted literal-only AST domain recognized by
`audit_pure_test_contract`. It uses `run_pure_selection` to determine eligible
nodes, then executes actual pytest for those nodes in a fresh interpreter.
It is not the existing `select-run` Phase 3 pipeline and does not implement
optimized general pytest selection. On any rejected contract it returns
`fallback` with exit code 4 and **does not run tests**; the caller must run
normal full pytest. `--full` executes all audited tests, useful for differential
comparisons. Local execution is explicitly trusted, not a security sandbox.

The subprocess disables third-party plugin autoload and inherited pytest options,
sets a controlled source import path, and suppresses bytecode writes. The source
AST audit forbids fixtures, conftest, plugins, hooks, mutable state, arbitrary
imports, and configuration. The Python/pytest installation and process environment
are still trusted; arbitrary malicious code and external side effects are out of
scope. This proof applies only to the literal-only micro-domain.

Verified in this environment: 36 targeted selection tests passed. The entire
repository regression suite was attempted but timed out with failures in unrelated
subsystems; full regression, Ruff, Mypy, Windows and Docker are NOT verified.

Synthetic benchmark (`PYTHONPATH=src python tools/benchmark_phase4_pytest.py`):
5 runs each, 12 literal-only tests, 1 impacted source; median optimized 1.162s,
full 1.098s; speedup 0.945x (optimized slower). These are local real pytest
wall-clock timings and **not evidence of a general performance improvement**.

Remaining Phase 4 acceptance criteria: integrate a defensible isolation contract
into the existing Phase 3 `run_selected` pipeline, demonstrate actual useful
performance on representative repositories, adversarial cross-platform and
Docker differential verification, and pass full Ruff/Mypy/regression checks.
