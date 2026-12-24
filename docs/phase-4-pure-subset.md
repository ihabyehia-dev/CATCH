# Phase 4 literal-only prototype — NOT general optimized pytest

Status: **Phase 4A BLOCKED for the general CATCH pytest selection path. Phase 4B BLOCKED for general differential benchmarks.**

A new opt-in `catch pure-select-run PATH` command evaluates a deliberately tiny subset of Python tests **without executing repository code or invoking pytest**. This is not interchangeable with `catch select-run`. The existing `intelligent_select` / `run_selected` paths remain full-suite fail-closed.

Supported subset: top-level `src/<module>.py` functions with no arguments returning literal `str`, `int`, `bool`, or `None`; top-level `tests/test_*.py` files containing one direct `from module import function` and one test function asserting `function() == literal`. No fixture, hook, dynamic import, mutable state, decorators, plugins, package hierarchy, config files, symlinks, extra workspace entries, or non-modification changes. Changes must be modified audited production files. Any rejection returns `fallback`, **not a successful test run**. The caller must run normal full pytest on fallback. The evaluator does not execute source or test Python code; it interprets a tiny validated AST grammar.

This mode is a constrained proof-of-concept for independent tests, not a sound solution for real pytest suites. It is intentionally opt-in and separate from Phase 3 backends. The test runner is not a security sandbox for hostile repositories; AST parsing and filesystem inspection have their own resource limits, and the Git subprocess is not a general sandbox.

Tests: `tests/test_selection_pure.py` covers optimized exclusion, full/optimized outcome comparison within the subset, and adversarial fallbacks. It does **not** establish arbitrary pytest equivalence. `tools/benchmark_phase4_pure.py` records 5 runs each for eligible and configuration-fallback scenarios in `tools/phase4-pure-benchmark.json`. Those times measure the AST evaluator only; pytest execution comparison was not completed in this environment. Do not interpret evaluator-to-evaluator speedups as end-to-end pytest speedups.

Next requirements: enforce isolated pytest collection/execution across hooks/plugins/fixtures/runtime state; integrate a proof-backed selection decision with `run_selected` and Phase 3 execution; build genuine optimized-vs-full pytest differential tests and repeated wall-clock benchmarks; run Windows verification and complete full regression suite.
