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
