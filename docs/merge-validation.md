# CATCH unified candidate — merge and validation record

## Source and merge policy

- Foundation: DeepSeek's uploaded `CATCH-DEEPSEEK-FINAL.zip`, which contains the more extensive Phase 5–11 source, integration tests, and local Windows validation documentation.
- ChatGPT contribution incorporated: the standalone report's restrictive HTML Content Security Policy (`default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'`) from the ChatGPT dashboard design, adapted to DeepSeek's reporting API.
- Updated the pre-existing no-CSP assertion and added a regression test checking the CSP and HTML escaping.
- No other ChatGPT source modules were copied because their APIs overlap but are incompatible with DeepSeek's stronger orchestration. Blindly combining both would create conflicting interfaces and reduce reliability.
- No Rust code was added; this project is Python-based.

## Validation in this environment

- `PYTHONPATH=src python -m pytest -q tests/test_report.py tests/test_sentinel.py tests/test_intelligence.py`: **59 passed** (Python 3.13, Linux).
- A full-suite run was attempted but exceeded the execution window and **is not verified here**.
- The uploaded DeepSeek report records **413 passed, 16 skipped** on Windows, plus Ruff, Mypy, wheel and sdist checks; these are **reported results**, not independently reproduced on this merged snapshot.
- Ruff, Mypy, Windows, Docker and live Ollama checks were not independently completed for the merged snapshot.

## Important before pushing

1. Extract into a new folder; do not overwrite an active CATCH checkout.
2. Review the diff against the intended Git branch and check for unexpected files.
3. Install development dependencies and run `python -m pytest -q`, `python -m ruff check .`, `python -m ruff format --check .`, `python -m mypy src`.
4. Validate CLI and release packaging in your target Windows environment.
5. Commit/push only after those checks pass. No remote operations were performed here.

This is a **merge candidate**, not a claim of production readiness.
