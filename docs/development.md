# Development

## Requirements

Python 3.12 or newer (CI matrix: 3.12 and 3.13), Git, an isolated environment.
No mandatory runtime dependencies. The `dev` extra adds pytest, Ruff and mypy; the optional `runtime` extra adds pytest and coverage for execution and Scope features.

From the trusted project checkout:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[runtime,dev]"
python -m ruff check .
python -m ruff format --check .
python -m mypy src
python -m pytest -q
```

On Windows use `.venv\\Scripts\\python.exe` instead of `python` if activation
is unavailable. Do not weaken execution policy.

## Phase 5-11 test layout

- `tests/test_forge.py` — deterministic candidate kinds, boundaries, no-exec,
  safe preview/write/collision/syntax and validation integration.
- `tests/test_sentinel.py` — categories, observed/inferred separation,
  traceback locations, grouping/comparison, malformed report rejection and
  real pytest integration.
- `tests/test_mutator.py` — operators, lambda/scope traversal, snapshot
  isolation, outcome classification, score denominator, budgets and request
  validation.
- `tests/test_intelligence.py` — task schemas, fake determinism, redaction,
  explicit source transmission, local-only Ollama config, local HTTP roundtrip,
  error/redirect/oversize handling and unavailable endpoints.
- `tests/test_verify.py` — default pipeline, failure/dependency skipping,
  selection/infrastructure semantics, coverage/mutation/generated-test gates,
  advisory AI isolation and option validation.
- `tests/test_report.py` — terminal/HTML rendering, escaping/script-free HTML,
  honest missing data, preview bounds, safe atomic writes and malformed/oversize
  reads.
- `tests/test_cli_phases.py` — end-to-end CLI tests and exit codes for new
  commands.

## Quality gates and benchmark

```bash
python -m ruff check .
python -m ruff format --check .
python -m mypy src
python -m pytest -q
python tools/benchmark_phase5_11.py --iterations 3
```

The benchmark writes `tools/phase5-11-benchmark.json` and records host,
fixture and run details. It is a synthetic reproducible measurement, not a
general performance claim.

Build and smoke-test:

```bash
python -m pip install build
python -m build
python -m venv /tmp/catch-wheel-check
/tmp/catch-wheel-check/bin/python -m pip install dist/catch_testing-0.1.0-py3-none-any.whl
/tmp/catch-wheel-check/bin/catch --version
```

Use the platform-appropriate virtual environment executable on Windows.

## Conventions

Typed source code checked with strict mypy; frozen models and explicit JSON;
standard-library-only runtime. Tests use synthetic temporary repositories,
real CLI subprocesses and regression fixtures. POSIX permission and symlink
tests may be skipped when the platform or privilege level makes them invalid.

## Branch policy

Feature branches start from main. Keep changes reviewable and avoid rewriting
shared history. Require the CI matrix and review before integration.
Never push directly to main for feature development.
