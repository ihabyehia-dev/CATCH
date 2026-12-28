# Phase 3E: End-to-end pipeline

`catch run PATH` combines static Lens analysis with one instrumented pytest run via Scope.
Scope's single execution yields both test cases and coverage, avoiding duplicate
execution of potentially stateful tests. Output is versioned JSON by default.

```shell
catch run . --backend docker --pytest-arg=-q
catch run . --backend local --trust-local --python python --pytest-arg=-q
# Optional explicit override; omit --source to auto-detect production code
catch run . --backend local --trust-local --python python --source src
```

Docker requires a prebuilt `catch-pytest:3.12` image and Docker availability.
Local execution **runs project code on the host** and requires `--trust-local`.
No dependencies are installed at execution time. The Docker backend retains
its existing network, privilege, resource and workspace restrictions.

The JSON report contains `schema_version`, `project`, `backend`, `analysis`,
`coverage`, `complete`, `tests_passed`, and separate stage `errors`. A failed
pytest assertion can coexist with complete coverage. `tests_passed` is `null`
when coverage collection did not produce a valid report. The `coverage` object
includes per-test results, the resolved `sources` list and per-file executable,
missing and covered lines. Omitting `source` auto-detects production roots and
excludes test files; an explicit source override is honored unchanged.

Exit codes: 0 for complete successful analysis and tests; 2 for invalid options
or missing local authorization; 3 for invalid project paths; 4 for failed tests,
incomplete reports, or analysis diagnostics.

Limitations: Python/pytest only; line coverage, not branch coverage; a
missing instrumentation dependency produces an incomplete report. Static Lens
analysis runs before the selected test backend and does not execute code.

## Unified Phase 5-11 workflow

`catch verify PATH` supersedes running each phase manually when a single
staged verification report is wanted. It can enable analysis, discovery,
execution, diagnostics, optional selection (Git), generated-test validation,
line coverage, mutation testing and advisory AI interpretation, with gates such
as `--min-coverage`, `--min-mutation-score`, `--max-test-failures` and
`--max-collection-errors`. Reports can be saved as JSON and standalone HTML via
`--report PATH --html PATH`, and rendered later with
`catch report JSON_REPORT --format html|json|text`.

Local execution for `run`, `select-run`, `select-record`, `forge --validate`,
`sentinel`, `mutate` and `verify` always requires `--trust-local`. Phase 5-11
runtime defaults use Docker when available; Docker-backed execution requires an available Docker engine and prebuilt image; verify it independently in the intended environment. The Phase 5–11 benchmark is recorded in `tools/phase5-11-benchmark.json`.
