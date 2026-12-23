# Phase 3E: End-to-end pipeline

`catch run PATH` combines static Lens analysis with one instrumented pytest run via Scope.
Scope's single execution yields both test cases and coverage, avoiding duplicate
execution of potentially stateful tests. Output is versioned JSON by default.

```shell
catch run . --backend docker --source src --pytest-arg=-q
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
includes per-test results and per-file executable, missing and covered lines.

Exit codes: 0 for complete successful analysis and tests; 2 for invalid options
or missing local authorization; 3 for invalid project paths; 4 for failed tests,
incomplete reports, or analysis diagnostics.

Limitations: Python/pytest only; line coverage, not branch coverage; a
missing instrumentation dependency produces an incomplete report. Static Lens
analysis runs before the selected test backend and does not execute code.
