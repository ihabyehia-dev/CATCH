# CATCH Phases A–D validation record

## Identity and scope

| Field | Value |
| --- | --- |
| Repository | `C:\Users\User\CATCH-PR04` |
| Branch | `feat/pr09` |
| HEAD | `732002340582171a13b5f6478f4561747f9d18cc` |
| Working tree | Uncommitted changes (35 modified tracked files, new `src/catch/_winfs.py`, audit scripts/results/reports untracked); pre-existing untracked user files preserved |
| Validation date / mode | Local offline audit on the working tree; not committed, not pushed, no network or installs |
| Interpreter prefix | `.venv\Scripts\python.exe` (literal `python` is not on PATH in this shell) |

All results below apply to the uncommitted working tree based on the HEAD above. Nothing in this
report verifies the committed branch state, CI, Linux or Docker.

## Environment

- OS: `Windows-11-10.0.26300-SP0` (Windows 11 x86-64)
- Python: `3.12.10` at `C:\Users\User\CATCH-PR04\.venv\Scripts\python.exe`
- Tools: pytest `9.2.0`, ruff `0.17.8`, mypy `2.5.0`, coverage `7.18.1`, build `1.6.1`
- Missing build dependencies: `setuptools` (`ModuleNotFoundError`), `wheel` (`ModuleNotFoundError`)
- Docker: CLI `29.10.1` present; daemon connection failed for
  `npipe:////./pipe/dockerDesktopLinuxEngine`; `DockerBackend().is_available()` printed `False`

## Primary test run

Command:

```powershell
.venv\Scripts\python.exe -m pytest -q
```

Result: **614 passed, 16 skipped in 100.90s (0:01:40)**, exit code 0.

Skipped tests (16), with exact reasons:

| Test file / line | Reason |
| --- | --- |
| `tests/test_cli.py:133` | Windows disallows control characters in filenames |
| `tests/test_discovery.py:122` | POSIX non-root permission test |
| `tests/test_discovery.py:207` | POSIX FIFO required |
| `tests/test_parser.py:226` | POSIX FIFO required |
| `tests/test_pipeline_docker.py:15` | Docker unavailable |
| `tests/test_pytest_docker_integration.py:41` | Linux Docker engine required |
| `tests/test_pytest_docker_integration.py:69` | Linux Docker engine required |
| `tests/test_runtime_docker.py:176` | Docker engine unavailable |
| `tests/test_runtime_docker.py:187` | Docker engine unavailable |
| `tests/test_runtime_docker.py:202` | Docker engine unavailable |
| `tests/test_runtime_docker.py:217` | Docker engine unavailable |
| `tests/test_runtime_docker.py:232` | Docker engine unavailable |
| `tests/test_runtime_docker.py:251` | Docker engine unavailable |
| `tests/test_runtime_snapshot.py:234` | POSIX permissions required |
| `tests/test_runtime_snapshot.py:263` | POSIX permissions required |
| `tests/test_scope_docker.py:27` | Docker engine unavailable |

Skip totals: 10 Docker-related skips (not run) and 6 platform-specific skips: 5 POSIX-specific
skips (2 discovery permission/FIFO, 1 parser FIFO, 2 snapshot permissions) plus 1
Windows-unsupported control-character filename test. None were counted as passes.

Additional focused test runs executed during implementation and all passed, including:

- `tests/test_scope.py`, `tests/test_verify.py`: 38 passed (latest combined run).
- `tests/test_runtime_snapshot.py`, `tests/test_runtime_docker.py`,
  `tests/test_runtime_security.py`, `tests/test_pytest_adapter.py`,
  `tests/test_selection_pytest_pure.py`, `tests/test_selection_evidence.py`: 93 passed, 8 skipped
  (2 POSIX permissions + 6 Docker engine unavailable).
- The final full suite above supersedes these focused runs as the authoritative count.

## Phase A validation evidence

Auto-detection and bounded fail-closed tests (all passed on Windows):

- `tests/test_scope.py::test_scope_default_src_layout_measures_only_production`
- `tests/test_scope.py::test_scope_default_flat_package_layout_measures_only_production`
- `tests/test_scope.py::test_scope_default_flat_module_layout_excludes_test_files_and_honors_override`
- `tests/test_scope.py::test_scope_explicit_file_source_normalizes_prefix`
- `tests/test_scope.py::test_scope_default_src_layout_includes_top_level_production_modules`
- `tests/test_scope.py::test_scope_default_without_production_sources_does_not_invent_coverage`
- `tests/test_scope.py::test_scope_default_ignores_linked_production_roots`
- `tests/test_scope.py::test_scope_bounded_discovery_failure_is_not_reported_complete`
- `tests/test_scope.py::test_scope_missing_root_is_not_reported_complete`

Forge writer hardening tests (passed on Windows):

- `tests/test_forge_writer.py::test_write_rejects_parent_link_created_after_status_check`
- `tests/test_forge_writer.py::test_write_detects_parent_swap_after_directory_open`
- `tests/test_forge_writer.py::test_write_cleans_up_or_restores_when_post_write_check_fails`
- `tests/test_forge_writer.py::test_overwrite_preserves_existing_file_when_backup_fails`
- `tests/test_forge_writer.py::test_write_rejects_non_directory_parent_component`
- `tests/test_forge_writer.py::test_write_rejects_windows_junction_destination_component`
- `tests/test_forge_writer.py::test_overwrite_fails_closed_when_backup_identity_differs`

Snapshot hardening tests (passed on Windows):

- `tests/test_runtime_snapshot.py::test_snapshot_excludes_expanded_credential_and_secret_files`
- `tests/test_runtime_snapshot.py::test_snapshot_excluded_secret_does_not_consume_byte_budget`
- `tests/test_runtime_snapshot.py::test_snapshot_entry_limit_counts_excluded_entries`
- `tests/test_runtime_snapshot.py::test_snapshot_skips_symlinks`
- `tests/test_runtime_snapshot.py::test_snapshot_windows_detects_file_substitution`
- `tests/test_runtime_snapshot.py::test_snapshot_windows_detects_directory_substitution`
- `tests/test_runtime_snapshot.py::test_snapshot_rejects_symlink_root`

POSIX descriptor-based Forge/snapshot branches are implemented in source but were not executed on
this Windows host; the POSIX permission tests above were skipped.

## Phase B validation evidence

Environment tests (passed):

- `tests/test_runtime_security.py::test_windows_environment_is_case_insensitive_and_deduplicated`
- `tests/test_runtime_security.py::test_windows_environment_normalizes_single_mixed_case_inherited_key`
- `tests/test_runtime_security.py::test_windows_environment_override_replaces_inherited_key_regardless_of_case`
- `tests/test_runtime_security.py::test_windows_environment_duplicate_override_keys_do_not_duplicate_logical_key`
- `tests/test_runtime_security.py::test_posix_environment_is_case_sensitive`
- `tests/test_runtime_security.py::test_environment_filters_docker_variables_unless_requested`
- `tests/test_runtime_security.py::test_environment_overrides_reject_invalid_entries`

Outcome semantics tests (passed):

- `tests/test_pytest_adapter.py::test_pytest_reports_xfail_and_nonstrict_xpass`
- `tests/test_pytest_adapter.py::test_pytest_strict_xpass_is_a_failure`
- `tests/test_scope.py::test_scope_reports_xfail_and_nonstrict_xpass`
- `tests/test_scope.py::test_scope_reports_strict_xpass_as_failure`
- `tests/test_verify.py::test_xfail_and_nonstrict_xpass_pass_verification_with_coverage`
- `tests/test_verify.py::test_strict_xpass_fails_verification_gate`
- `tests/test_pytest_adapter.py::test_decode_accepts_six_outcomes_and_invalid_byte_noise`
- `tests/test_scope.py::test_scope_decode_accepts_six_outcomes_with_replacement_noise`

Encoding tests (passed; Docker wire-format unit tests run, Docker engine tests skipped):

- `tests/test_runtime_security.py::test_local_backend_decodes_invalid_output_bytes_with_replacement`
- `tests/test_runtime_security.py::test_local_backend_sets_utf8_io_and_preserves_path`
- `tests/test_selection_pytest_pure.py::test_real_pytest_subprocess_uses_explicit_utf8_replacement`
- `tests/test_runtime_docker.py::test_docker_command_uses_explicit_utf8_replacement`
- `tests/test_runtime_docker.py::test_docker_initialization_failure_decodes_invalid_bytes`
- `tests/test_runtime_docker.py::test_docker_preparation_failure_decodes_invalid_bytes`

### B2: Six unexplained failures investigation

Search scope included tracked `docs/` and `tests/`, root untracked `.txt`/`.py` artifacts and
`CATCH_LIVE_TEST` / `CATCH_STRESS_TEST` JSON/text files. Findings:

- No run log listing six failing tests or six failure identities was found.
- Search hits for "unexplained" were only a sentinel test fixture exception type
  (`UnexplainedFailure` in `tests/test_sentinel.py`), unrelated to a six-failure incident.
- `CATCH_LIVE_TEST/verification-report.json` reports `overall: passed` with 4 passed tests.
- `CATCH_STRESS_TEST/mutation-results.json` (UTF-8 BOM) reports 90 killed / 8 survived mutants,
  score 91.84, not six test failures.
- Full local suite passes 614 tests.

Result: **inconclusive / unresolved**. The six failures cannot be identified from available
evidence; no false attribution was made.

## Phase C validation evidence

### C1 reproducible evidence benchmark

Script: `scripts/benchmark_evidence_lookup_pr09.py`
Raw artifact: `docs/phase-a-d-benchmark-results.json`
Command: `.venv\Scripts\python.exe scripts\benchmark_evidence_lookup_pr09.py`

Recorded environment: Windows-11-10.0.26300-SP0, Python 3.12.10, 28 logical CPUs,
`.venv\Scripts\python.exe`.

Dataset: generated deterministic temporary workspace with 100 source files, 60 test files,
50% of tests mapped to one source file; sizes 1000, 3000 and 6000 tests. Baseline is the HEAD
implementation using list membership and linear `next()` duration lookup; optimized is the
current `set`/dict lookup implementation. Method: 2 warmups, warm filesystem cache, alternating
baseline/optimized order, `time.perf_counter` around each `build_evidence` call, full output
equality asserted on every size. Iterations: 9 at 1000, 9 at 3000, 7 at 6000.

| Tests | Baseline median / mean / stdev (s) | Optimized median / mean / stdev (s) | Baseline range (s) | Optimized range (s) | Speedup (median) |
| ---: | --- | --- | --- | --- | ---: |
| 1000 | 0.049022 / 0.049235 / 0.000685 | 0.039876 / 0.040257 / 0.001308 | 0.048472–0.050748 | 0.039062–0.042507 | 1.229x |
| 3000 | 0.125635 / 0.125931 / 0.001283 | 0.042132 / 0.042098 / 0.001003 | 0.123927–0.128301 | 0.040477–0.043408 | 2.982x |
| 6000 | 0.376206 / 0.375634 / 0.000994 | 0.043588 / 0.044053 / 0.000932 | 0.373870–0.376684 | 0.042852–0.045253 | 8.631x |

Equivalent output was `true` at all three sizes. Raw per-iteration samples are stored in the JSON
artifact. Scope: local warm-cache microbenchmark of `build_evidence`; not a general claim for
other workloads or machines.

### C2 realistic mutation validation

Script: `scripts/validate_mutation_pr09.py`
Raw artifact: `docs/phase-a-d-validation-results.json`
Command: `.venv\Scripts\python.exe scripts\validate_mutation_pr09.py`

Fixture copies were made under temporary directories from `CATCH_LIVE_TEST` and
`CATCH_STRESS_TEST`; original directories were hashed before and after and were unchanged
(`originals_untouched: true`):

- `CATCH_LIVE_TEST`: `d0053b25bc6334aaaf06922b503950935b37eed16ee23d089f3ce0f957ab8cbb`
- `CATCH_STRESS_TEST`: `a0cec118a4a21f9035583977291369be15a3019223467ca82c4ddf292a786b4d`

| Case | Observed result |
| --- | --- |
| Live Verify (`CATCH_LIVE_TEST`) | overall `passed`, complete `true`, all 6 stages passed, execution 4 passed / 0 failed / 0 skipped / 0 xfail / 0 xpass, coverage 100.0% (`src/business.py`, `src/calculator.py`; sources `["src"]`), mutation 13 killed / 0 survived, score 100.0%, original_preserved true, workspace_cleaned true, all gates true, 4.965 s |
| Stress mutation full vs selected (`CATCH_STRESS_TEST`, `src/orders.py`, budget 18/18) | both 18 killed / 0 survived, score 100.0%, identical 18-element statuses, full 6.597 s vs selected 6.660 s; selected mode `fallback`, selected_mutants 0, reason `project or pytest options not eligible for selection`; both original_preserved true, workspace_cleaned true |
| Stress bounded Verify (`CATCH_STRESS_TEST`) | overall `passed`, complete `true`, 37 tests passed, coverage 98.46153846153847% (`src/orders.py`, sources `["src"]`), mutation 10 killed / 0 survived (max per file default 10), score 100.0%, all gates true, original_preserved true, workspace_cleaned true, 4.400 s |

The realistic fixtures fall outside the restricted pure-test selection contract and correctly use
fallback; selection did not change mutation semantics. The existing restricted-domain benchmark
(`scripts/benchmark_mutation_selection_pr04.py`, artifact
`docs/phase-a-d-mutation-selection-benchmark.json`) was also run: 3 repeats, 12 source/test pairs,
full tests executed 24 vs selected 2, `selection_mode: "optimized"`, equal counts/score in all
runs, full median 1.1393 s vs optimized 0.9876 s (13.31% median speedup). This applies only to the
literal-only microdomain.

### C4 Windows / Docker check details

- `DockerBackend().is_available()` returned `False`.
- Docker CLI: `Client: Docker Engine - Community Version 29.10.1 ... OS/Arch: windows/amd64`;
  connection failed: `failed to connect to the docker API at
  npipe:////./pipe/dockerDesktopLinuxEngine ... The system cannot find the file specified.`
- Docker-engine tests were skipped by pytest (10 skips listed above); no Docker image build,
  container execution or Linux snapshot execution occurred. Docker validation is **NOT RUN**.

## Phase D static gates and build check

| Command (executed with `.venv\Scripts\python.exe`) | Exit | Result details |
| --- | ---: | --- |
| `-m pytest -q` | 0 | 614 passed, 16 skipped in 100.90s |
| `-m ruff check .` | 1 | 5 `I001` errors in pre-existing untracked files: `CATCH_LIVE_TEST\tests\test_business.py`, `CATCH_LIVE_TEST\tests\test_calculator.py`, `CATCH_STRESS_TEST\src\orders.py`, `CATCH_STRESS_TEST\tests\test_orders.py`, `PR04_DEBUG.py` |
| `-m ruff format --check .` | 1 | 7 pre-existing untracked files would be reformatted: `CATCH_LIVE_TEST\src\business.py`, `CATCH_LIVE_TEST\src\calculator.py`, `CATCH_LIVE_TEST\tests\test_business.py`, `CATCH_LIVE_TEST\tests\test_calculator.py`, `CATCH_STRESS_TEST\src\orders.py`, `CATCH_STRESS_TEST\tests\test_orders.py`, `PR04_DEBUG.py`; 169 files already formatted |
| `$tracked = git ls-files -- '*.py'` then `-m ruff check $tracked` | 0 | all 131 tracked Python files clean |
| `$tracked = git ls-files -- '*.py'` then `-m ruff format --check $tracked` | 0 | 131 tracked Python files already formatted |
| `-m mypy src` | 0 | `Success: no issues found in 64 source files` |
| `git diff --check` | 0 | no whitespace errors; Git emitted LF→CRLF notices for 5 files |

Note: our modified/new Python files are included in all checked tracked files or explicit scoped
runs and are lint/format clean. They were not modified by allowance to touch the pre-existing
untracked user fixtures/debug file.

### CI matrix inspection

`.github/workflows/ci.yml`:

- Matrix: `ubuntu-24.04` and `windows-latest`, Python `3.12` and `3.13`; `fail-fast: false`;
  `permissions: contents: read`.
- Steps: checkout (no persisted credentials), setup-python, `pip install -e ".[runtime,dev]"`,
  `ruff check .`, `ruff format --check .`, `mypy src`, Linux only `docker pull python:3.12-slim`
  and `docker build --pull=false -f docker/pytest.Dockerfile -t catch-pytest:3.12 .`,
  `pytest -q`, `pip install build`, `python -m build`, `python tools/verify_distribution.py dist`.
- Local qualification: not executed. CI checkout would not contain the untracked local fixtures
  that cause local unscoped Ruff failures, but that is an inference only; CI has not been run.

### Build / distribution artifacts

`setuptools` and `wheel` are absent from `.venv`; `python -m build` with the project's
`setuptools.build_meta` backend cannot run offline without installing those build requirements,
and package installation is out of scope. No local wheel/sdist was built, `tools/verify_distribution.py`
was not run, and no SHA-256 artifact checksum can be recorded. Environment probes showed
`build==1.6.1` only.

## Integrity and final status checks

- `git diff --check`: exit 0.
- Pre-existing untracked files untouched; fixture SHA-256 identical before/after validation.
- Working tree status after validation: 35 modified tracked files; untracked new
  `src/catch/_winfs.py`, 2 audit scripts, 3 JSON artifacts and 3 Phase A–D reports; pre-existing
  untracked user artifacts remain present.
- No commits, tags, pushes, remote access or package installations were performed.

## Unverified / limitation summary

1. POSIX Forge/snapshot descriptor branches and POSIX-only tests were not runtime-executed on
   this Windows host.
2. Docker daemon unavailable: all Docker execution/integration tests and Linux container checks
   are NOT RUN; `docker/pytest.Dockerfile` was not built.
3. CI matrix (Linux, Windows in clean checkout, Python 3.13) was not run.
4. Local build/distribution verification and SHA-256 checksums were not produced due missing
   offline build dependencies and no-install constraint.
5. Unscoped local Ruff check/format fail solely on pre-existing untracked user files; cannot be
   fixed without touching user work.
6. Six unexplained failures remain unidentifiable from available repository evidence.
