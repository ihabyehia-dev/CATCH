# Phase 4 review addendum (2026-12-23)

## Verified correction

`detect_changes(base=...)` now checks the working tree and staged index against the requested base, and includes untracked files. A `base..HEAD` comparison alone can omit local changes. Three regression tests cover modified, staged, and untracked files against `HEAD`.

## Optimization safety boundary

The existing optimized mode intentionally runs the full suite. Historical per-test coverage is an observation, not a proof of independence under modified Python source. Static import graphs cannot account for all runtime imports, fixture side effects, plugins, subprocesses, and shared state. No general-purpose exclusion mechanism is enabled by this patch.

## Verification

`PYTHONPATH=src python -m pytest -q tests/test_selection.py tests/test_selection_evidence.py`: 16 passed in this container. The full test suite timed out in this environment. Ruff and Mypy must be verified on the Windows host. No benchmark or speedup claim is made.

## Release gate

NOT MERGE READY for the intended Phase 4 optimization. Keep fail-closed behavior until a separately specified, audited independence contract is implemented and differential-tested.
