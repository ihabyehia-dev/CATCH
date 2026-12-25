# Distribution verification

CI builds a source distribution and a wheel, then installs the wheel into a
new virtual environment without using the repository's editable installation
or fetching runtime dependencies. The verification runs from a temporary
directory outside the checkout and checks distribution metadata, Lens imports,
and both the console script and module version commands.

To reproduce locally in a trusted development environment:

```bash
python -m pip install build
python -m build
python tools/verify_distribution.py dist
```

Use a fresh dist directory containing exactly one CATCH wheel. This is an
installation smoke test, not a release or a full performance benchmark.

## Phase 5–11 release validation

Before release, build both the wheel and source distribution, verify the wheel in a clean environment with `tools/verify_distribution.py`, and smoke-test the source distribution in a separate clean environment. Confirm that the CI Python/platform matrix passes. Offline builds may require pre-cached build dependencies. Local wheel checks are not proof that the complete CI matrix, Docker integration or release provenance has been validated.
