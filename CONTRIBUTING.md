# Contributing to CATCH

Thanks for your interest in CATCH. This is an early-alpha Python testing and analysis project; Phases 1–3 are merged, and Phase 4 is in development.

## Before contributing

- Search existing [issues](https://github.com/ihabyehia-dev/CATCH/issues) and discuss substantial changes before implementing them.
- Provide a minimal reproduction, expected and observed behavior, revision, Python version, operating system and relevant backend for bug reports.
- Do not post tokens, credentials, private source or sensitive report content. See [security guidance](docs/security.md).

## Development setup

Use Python 3.12 or newer and a trusted checkout.

```bash
git clone https://github.com/ihabyehia-dev/CATCH.git
cd CATCH
python -m venv .venv
```

Activate the environment, then install the package with development and runtime extras:

```bash
python -m pip install -e ".[runtime,dev]"
```

On Windows, use `& .\.venv\Scripts\python.exe` in PowerShell if you prefer not to activate the environment. On Linux/macOS, activate with `source .venv/bin/activate`.

For Docker integration, follow the [Docker setup instructions](docs/pytest-docker.md) and [Scope setup](docs/scope.md). A skipped Docker test does not establish Docker integration success.

## Development checks

From the repository root, in the installed environment:

```bash
python -m ruff check .
python -m ruff format --check .
python -m mypy src
python -m pytest -q
```

Include regression tests for behavioral changes. Preserve typed contracts, deterministic analysis, conservative dependency semantics, execution trust boundaries and resource restrictions. Do not weaken these to make tests pass. Review [architecture](docs/architecture.md), [engineering decisions](docs/decisions.md) and [limitations](docs/limitations.md).

## Pull requests

- Branch from the appropriate current base; avoid unrelated changes.
- Use descriptive commits and a focused PR explaining the motivation, scope and limitations.
- Update public documentation when behavior changes.
- Record actual checks run, relevant skips and any failures. Do not claim validation that was not performed.
- Wait for required CI checks and address review feedback before merging.

For documentation-only changes, keep application code untouched and verify formatting, examples and links.

The project uses the [MIT license](LICENSE). Submit only material you are authorized to contribute under that license and disclose material generated or adapted from external sources where relevant.
