# Development

## Requirements

Python 3.12 or newer (CI matrix: 3.12 and 3.13), Git, an isolated environment.
No runtime dependencies. The dev extra adds pytest, Ruff and mypy.

From the trusted project checkout:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
python -m ruff check .
python -m ruff format --check .
python -m mypy src
python -m pytest -q
```

On Windows use `.venv\\Scripts\\python.exe` instead of `python` if activation
is unavailable. Do not weaken execution policy.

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
