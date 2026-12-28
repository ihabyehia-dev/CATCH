# CATCH Phases A–D engineering audit report

## Repository and audit scope

| Field | Value |
| --- | --- |
| Repository | `C:\Users\User\CATCH-PR04` |
| Branch | `feat/pr09` |
| HEAD | `732002340582171a13b5f6478f4561747f9d18cc` (`perf(mutator): cache original AST serialization per source file`) |
| Working tree | Uncommitted local work: 35 tracked files modified, new source `src/catch/_winfs.py`, audit scripts/results and these reports untracked |
| Audit type | Local, offline engineering audit of the uncommitted working tree |
| Commit / push | None. Findings describe the working tree based on the HEAD above and have not been verified against the committed SHA or CI. |

Pre-existing untracked user work was preserved and not modified:
`CATCH_LIVE_TEST/`, `CATCH_STRESS_TEST/`, `CATCH_PR09_SOURCE.zip`,
`PR04_DEBUG.py`, `PR04_ENGINE_INTEGRATION.txt`, `PR04_IMPLEMENTATION_CONTEXT.txt`,
`PR04_MUTATION_ENGINE.txt`, `PR04_TEST_REVIEW.txt`,
`PR07_SECURITY_README.txt`, `scripts/_snapshot_pr07_reference.py`,
`scripts/benchmark_snapshot_pr07.py`, `scripts/benchmark_snapshot_pr07_ab.py`.

### Environment

| Component | Observed value |
| --- | --- |
| OS | Windows 11 (`Windows-11-10.0.26300-SP0`), x86-64 host |
| Interpreter | `.venv\Scripts\python.exe`, Python 3.12.10 |
| Test/lint/type tools | pytest 9.2.0, ruff 0.17.8, mypy 2.5.0, coverage 7.18.1 |
| Build tooling | `build` 1.6.1 installed; `setuptools` and `wheel` are **not installed** (`ModuleNotFoundError`) |
| Docker | CLI 29.10.1 present; daemon unreachable (`failed to connect ... dockerDesktopLinuxEngine`), `DockerBackend().is_available()` is `False` |
| Network / installs / credentials | No network access, package installations, credentials, commits, tags, pushes or remote fetches were used |

---

## Phase A — Coverage source planning and filesystem hardening

### A1: Reliable coverage source auto-detection

Implementation in `src/catch/scope/coverage.py`:

- `run_coverage(..., source: str | None = None)` auto-selects production Python sources when
  `source` is omitted, with deterministic ordering.
- Supported layouts include `src/` packages, root package directories, flat packages, top-level
  production modules and mixed layouts. Test files/directories, generated/vendor/cache
  directories and common non-production directories are excluded.
- Explicit `source` values (including `.` or a single file) bypass auto-detection unchanged.
- `sources` is reported in `CoverageResult`, JSON results, pipeline coverage, Verify coverage data
  and rendered reports.
- A workspace with no production source produces a **complete** result with empty `files`,
  empty `sources` and `percent=None`; it does not invent coverage.
- Discovery is bounded (`_AUTO_SCAN_ENTRY_LIMIT = 10_000`). Incomplete scans or a missing root set
  `_SourcePlan.discovery_error`; `run_coverage` returns a fail-closed `CoverageResult` with
  `report_complete=False`, `execution.outcome=INFRASTRUCTURE_FAILURE`, the incomplete-discovery
  error, and does not execute the test backend. Helper detection returns `(found, complete)` rather
  than treating a truncated scan as authoritative.
- Symlinks and Windows reparse points/junctions are skipped during auto-detection.

Regression coverage in `tests/test_scope.py` includes:
`test_scope_default_src_layout_measures_only_production`,
`test_scope_default_flat_package_layout_measures_only_production`,
`test_scope_default_flat_module_layout_excludes_test_files_and_honors_override`,
`test_scope_explicit_file_source_normalizes_prefix`,
`test_scope_default_without_production_sources_does_not_invent_coverage`,
`test_scope_default_src_layout_includes_top_level_production_modules`,
`test_scope_default_ignores_linked_production_roots`,
`test_scope_bounded_discovery_failure_is_not_reported_complete`,
`test_scope_missing_root_is_not_reported_complete`.

### A2: Forge filesystem hardening

Implementation in `src/catch/forge/writer.py` and new `src/catch/_winfs.py`:

- POSIX: opens and pins the destination parent chain using directory file descriptors with
  `O_DIRECTORY`, `O_NOFOLLOW` and `O_CLOEXEC` (where available), and performs mkdir/open/stat/link/
  replace/unlink operations relative to the pinned descriptors. Non-directory, link and junction
  destination components are rejected.
- Windows: `_winfs.py` opens pinned directory/file handles without `FILE_SHARE_DELETE`, rejects
  symlinks, junctions and other reparse points, and verifies handle/stat identities before and
  after commit. The `_ByHandleFileInformation` layout was corrected to use two 32-bit `FILETIME`
  fields for timestamps, and Windows identity conversion maps `st_dev` to the volume serial and
  `st_ino` to the 64-bit file index so pinned identities match `os.lstat` identities.
- New files are committed without clobbering existing files via a private temporary file and
  hard-link identity validation. Explicit overwrite creates and verifies a backup hard link against
  the original identity before replacement; failed post-write checks restore or safely clean up
  only the written temporary file matching its recorded identity. Unsupported hard-link volumes
  fail closed rather than weakening overwrite safety.
- Existing `destination_status` behavior is retained.
- Documentation explicitly notes that pinned handles and path-string operations narrow but do not
  eliminate filesystem races against equal/higher-privilege hostile processes, kernel/filesystem
  bugs or network filesystems.

Regression coverage in `tests/test_forge_writer.py` includes:
`test_rejects_collision_created_during_write`,
`test_write_rejects_parent_link_created_after_status_check`,
`test_write_detects_parent_swap_after_directory_open`,
`test_write_cleans_up_or_restores_when_post_write_check_fails`,
`test_overwrite_preserves_existing_file_when_backup_fails`,
`test_write_rejects_non_directory_parent_component`,
`test_write_rejects_windows_junction_destination_component`,
`test_overwrite_fails_closed_when_backup_identity_differs`.

### A3: Snapshot credential, filesystem and substitution protection

Implementation in `src/catch/runtime/backends/_snapshot.py`:

- Expanded filename/directory exclusions for credential, cloud, SSH and Terraform material
  (`.env*`, package/cloud configuration, private-key suffixes, SSH key names, Terraform
  state/vars, credential/secret data filenames). Ordinary `.py` files, tests, and ordinary
  configuration/directories named `secrets` are preserved. Excluded entries still count toward
  the snapshot entry limit; excluded secrets do not consume the copied byte budget.
- Symlinks and Windows junctions/reparse points are skipped during traversal; a symlink root is
  rejected.
- POSIX: snapshot traversal and file copying use directory/file descriptors with `lstat`/`fstat`
  identity checks and no-follow behavior where available, preventing path-based substitution
  between validation and copy.
- Windows: root, child directories and files are opened with pinned handles; handle identity is
  compared with the corresponding `lstat` identity; substitution of a file or directory after
  validation is detected and rejected. Path-string operations are not assumed to be race-safe.
- Documented limitations: the exclusion list is filename-based defense in depth, not a content
  scanner; unusual/renamed/encoded/inline secrets can still be copied.

Regression coverage in `tests/test_runtime_snapshot.py` includes:
`test_snapshot_excludes_expanded_credential_and_secret_files`,
`test_snapshot_excluded_secret_does_not_consume_byte_budget`,
`test_snapshot_entry_limit_counts_excluded_entries`,
`test_snapshot_skips_symlinks`,
`test_snapshot_windows_detects_file_substitution`,
`test_snapshot_windows_detects_directory_substitution`,
`test_snapshot_rejects_symlink_root`.
POSIX permission-specific snapshot tests are skipped on Windows (see validation report).

Documentation was updated in `README.md`, `docs/architecture.md`, `docs/end-to-end.md`,
`docs/limitations.md`, `docs/scope.md`, and `docs/security.md`.

---

## Phase B — Environment, pytest outcomes, encoding and failure investigation

### B1: Windows environment inheritance and overrides

Implementation in `src/catch/runtime/backends/_support.py` and callers:

- `controlled_environment(docker=..., overrides=..., environ=..., case_insensitive=...)` accepts
  arbitrary `Mapping` inputs and inherits only an explicit allowlist (`PATH`, `SYSTEMROOT`,
  `WINDIR`, `COMSPEC`, `PATHEXT`, `TEMP`, `TMP`, `TMPDIR`, `LANG`, `LC_ALL`, Docker variables only
  when `docker=True`). Secret-like inherited variables are never selected.
- On Windows (default case-insensitive), inherited keys are uppercased and deduplicated so no two
  keys represent the same logical Windows environment variable. Explicit overrides delete any
  inherited key matching the same logical name regardless of spelling and are inserted once.
- On POSIX (case-sensitive), distinct spellings remain distinct.
- Override validation rejects non-string keys/values, empty keys, keys containing `=` or NUL, and
  values containing NUL. Docker filtering keeps `DOCKER_*` variables when `docker=True` and
  excludes them when `docker=False`.
- `LocalBackend` and `pytest_pure` pass controlled overrides, including `PYTHONIOENCODING=utf-8`,
  and selection Git subprocesses use a controlled environment with optional locks disabled and
  system/global Git config disabled.

Regression coverage in `tests/test_runtime_security.py` includes:
`test_windows_environment_is_case_insensitive_and_deduplicated`,
`test_windows_environment_normalizes_single_mixed_case_inherited_key`,
`test_windows_environment_override_replaces_inherited_key_regardless_of_case`,
`test_windows_environment_duplicate_override_keys_do_not_duplicate_logical_key`,
`test_posix_environment_is_case_sensitive`,
`test_environment_filters_docker_variables_unless_requested`,
`test_environment_overrides_reject_invalid_entries`.

### B2: Six unexplained failures — investigation outcome

An offline search of the working tree, tracked documentation, tests and untracked local artifact
text/JSON files found **no record identifying six unexplained test failures**: no failing run
logs, no list of the six test names, and no matching report entry. `CATCH_LIVE_TEST`'s existing
verification report records `overall: passed`; `CATCH_STRESS_TEST` has mutation results, not six
test failures. The repository suite repeatedly passes locally (614 passed, 16 skipped).

Conclusion: the six failures could not be reproduced or attributed from available repository
evidence. This item is **unresolved/inconclusive**; no identities or root causes were invented.
Resolution requires the original run logs or a reproducible command/environment.

### B3: pytest XFAIL / XPASS / strict-XPASS semantics

Implementation in `src/catch/testing/pytest_adapter.py`, `src/catch/scope/coverage.py`,
`src/catch/verify/engine.py`, `src/catch/verify/models.py` and consumers:

- `PYTEST_OUTCOMES` and result counts always contain all six outcomes:
  `passed`, `failed`, `skipped`, `error`, `xfail`, `xpass`.
- Child collectors classify a skipped report carrying `wasxfail` as `xfail`, a passed report with
  `wasxfail` as `xpass`, and a failed report as `failed`/`error`. A strict XPASS report is
  classified as failed by pytest (no `wasxfail` override), yielding exit code 1, a failing
  `test-failures` gate and failed overall verification.
- Verify schema validation and report decoders accept the six outcomes; existing consumers
  (mutator, quickstart, sentinel, report rendering, CLI/pipeline) were updated for the expanded
  counts.

Regression coverage:
`tests/test_pytest_adapter.py::test_pytest_reports_xfail_and_nonstrict_xpass`,
`tests/test_pytest_adapter.py::test_pytest_strict_xpass_is_a_failure`,
`tests/test_scope.py::test_scope_reports_xfail_and_nonstrict_xpass`,
`tests/test_scope.py::test_scope_reports_strict_xpass_as_failure`,
`tests/test_verify.py::test_xfail_and_nonstrict_xpass_pass_verification_with_coverage`,
`tests/test_verify.py::test_strict_xpass_fails_verification_gate`.

### B4: Subprocess decoding and invalid-byte handling

- `LocalBackend` captures process bytes and decodes with UTF-8 (`errors="replace"`), sets
  `PYTHONIOENCODING=utf-8` and uses controlled overrides.
- `pytest_pure` and Docker subprocess calls specify `encoding="utf-8", errors="replace"`.
- Structured pytest/Docker envelopes are emitted/parsed robustly so invalid-byte replacement noise
  does not corrupt the JSON envelope or structured fields.
- Selection Git subprocesses use controlled environment/tool environment settings.

Regression coverage includes:
`tests/test_runtime_security.py::test_local_backend_decodes_invalid_output_bytes_with_replacement`,
`tests/test_runtime_security.py::test_local_backend_sets_utf8_io_and_preserves_path`,
`tests/test_pytest_adapter.py::test_decode_accepts_six_outcomes_and_invalid_byte_noise`,
`tests/test_pytest_adapter.py::test_run_pytest_parses_envelope_despite_replacement_noise`,
`tests/test_scope.py::test_scope_decode_accepts_six_outcomes_with_replacement_noise`,
`tests/test_selection_pytest_pure.py::test_real_pytest_subprocess_uses_explicit_utf8_replacement`,
`tests/test_runtime_docker.py::test_docker_command_uses_explicit_utf8_replacement`,
`tests/test_runtime_docker.py::test_docker_initialization_failure_decodes_invalid_bytes`,
`tests/test_runtime_docker.py::test_docker_preparation_failure_decodes_invalid_bytes`.

---

## Phase C — Performance optimization and realistic validation

### C1: Eliminate quadratic evidence lookups

`src/catch/selection/evidence.py` now builds `known = set(names)` for collection,
unknown-test validation and sorted membership, and a `durations` dict for O(1) duration lookup
instead of repeated list membership and linear `next(...)` scans. Duplicate/collection validation,
unknown-test rejection, complete/passing preconditions, sorted output and record contents are
preserved.

Regression coverage in `tests/test_selection_evidence.py`:
`test_build_evidence_matches_sorted_reference_and_preserves_identity`,
`test_build_evidence_large_collection_is_linear_and_ordered` (3000 tests),
`test_build_evidence_rejects_invalid_collections`,
`test_build_evidence_requires_complete_passing_collection`.

Measured local benchmark (`scripts/benchmark_evidence_lookup_pr09.py`, results in
`docs/phase-a-d-benchmark-results.json`): identical output verified at every size; baseline HEAD
O(n²) implementation vs optimized implementation on 100 source files / 60 test files / 50%
covered tests, warm cache, alternating order, 2 warmups:

| Tests | Iterations | Baseline median | Optimized median | Speedup |
| --- | ---: | ---: | ---: | ---: |
| 1000 | 9 | 0.049022 s | 0.039876 s | 1.229x |
| 3000 | 9 | 0.125635 s | 0.042132 s | 2.982x |
| 6000 | 7 | 0.376206 s | 0.043588 s | 8.631x |

Baseline grows roughly quadratically with test count; optimized stays near-constant (fingerprint/
manifest I/O dominates) with linear test handling. Variance and raw samples are recorded in the
JSON artifact. This is a local microbenchmark, not a general performance guarantee.

### C2: Realistic local mutation validation

`scripts/validate_mutation_pr09.py` copied `CATCH_LIVE_TEST` and `CATCH_STRESS_TEST` (src, tests,
pytest.ini) to temporary directories, never modifying originals. Results are in
`docs/phase-a-d-validation-results.json`:

- Original fixture SHA-256 values were identical before and after (`originals_untouched: true`):
  `CATCH_LIVE_TEST` `d0053b25bc6334aaaf06922b503950935b37eed16ee23d089f3ce0f957ab8cbb`,
  `CATCH_STRESS_TEST` `a0cec118a4a21f9035583977291369be15a3019223467ca82c4ddf292a786b4d`.
- `CATCH_LIVE_TEST` Verify (coverage + mutation, max mutants 20, max per file 10): overall
  `passed`, complete `true`, all stages passed, 4 tests passed (0 failed/skipped/xfail/xpass),
  coverage 100.0% over `src/business.py` and `src/calculator.py`, sources `["src"]`, mutation 13
  killed / 0 survived, score 100.0%, original preserved and workspace cleaned, all gates passed.
- `CATCH_STRESS_TEST` mutation comparison (`src/orders.py`, budget 18/18) full vs `select_tests`:
  identical 18 killed / 0 survived, score 100.0%, identical per-mutant statuses, original
  preserved and workspace cleaned. Selection correctly reported `selection_mode: "fallback"`
  (`selected_mutants: 0`, reason `project or pytest options not eligible for selection`) because
  the realistic fixture is outside the restricted pure-test selection domain; semantics were unchanged.
- `CATCH_STRESS_TEST` bounded Verify: overall `passed`, 37 tests passed, coverage 98.4615%,
  mutation 10 killed / 0 survived (default max per file 10), score 100.0%, all gates passed,
  original preserved/workspace cleaned.
- Existing pure-domain selection benchmark
  (`scripts/benchmark_mutation_selection_pr04.py`, saved to
  `docs/phase-a-d-mutation-selection-benchmark.json`): 3 repeats, 24 full tests vs 2 selected,
  selection mode `optimized`, identical counts/score, median 1.1393 s full vs 0.9876 s selected
  (13.31% median speedup). It applies only to the restricted literal-only microdomain.

### C3: Reproducible benchmark artifacts

- `scripts/benchmark_evidence_lookup_pr09.py` -> `docs/phase-a-d-benchmark-results.json`:
  records environment, dataset, iterations/warmups, method, raw samples, mean, stdev, min, max,
  median and speedup; output equality assertion.
- `scripts/validate_mutation_pr09.py` -> `docs/phase-a-d-validation-results.json`: records exact
  fixture copy method, options, timings, counts, gates, hashes and invariants.
- `docs/phase-a-d-mutation-selection-benchmark.json`: existing reproducible microbenchmark output.

### C4: Windows / Docker validation

- Windows: full suite and targeted A/B/C regression tests executed locally (see validation
  report); Windows pinned-handle/substitution behavior verified by tests.
- Docker: **NOT RUN**. Docker CLI exists but the daemon is unreachable; `DockerBackend` reports
  unavailable and 10 Docker-related tests are skipped. No Linux container build, Docker execution,
  read-only/network-isolation behavior or Linux-specific snapshot code was runtime-verified here.
  Windows results are not inferred to cover Docker or Linux.

---

## Phase D — Integrity, static analysis and qualification assessment

### Source integrity

- `git diff --check` exit code 0 (only Git CRLF conversion notices, no whitespace errors).
- Original local fixtures were not modified; hashes recorded before/after in validation JSON.
- Pre-existing untracked user artifacts remain untouched.
- No commits, branches, tags, pushes, pulls, clones or destructive Git operations were performed.
- New implementation file `src/catch/_winfs.py` and audit scripts/results/reports are untracked
  and included in the working tree only.

### Static analysis and test gates

Executed with `.venv\Scripts\python.exe` (the literal `python` command is not on PATH in this
shell; the venv interpreter is the project environment):

| Command | Result |
| --- | --- |
| `.venv\Scripts\python.exe -m pytest -q` | **PASS** — `614 passed, 16 skipped in 100.90s` |
| `.venv\Scripts\python.exe -m ruff check .` | **FAIL (exit 1)** — 5 `I001` errors, all in pre-existing untracked user files: `CATCH_LIVE_TEST/tests/test_business.py`, `CATCH_LIVE_TEST/tests/test_calculator.py`, `CATCH_STRESS_TEST/src/orders.py`, `CATCH_STRESS_TEST/tests/test_orders.py`, `PR04_DEBUG.py` |
| `.venv\Scripts\python.exe -m ruff format --check .` | **FAIL (exit 1)** — 7 pre-existing untracked user files would be reformatted: `CATCH_LIVE_TEST/src/business.py`, `CATCH_LIVE_TEST/src/calculator.py`, `CATCH_LIVE_TEST/tests/test_business.py`, `CATCH_LIVE_TEST/tests/test_calculator.py`, `CATCH_STRESS_TEST/src/orders.py`, `CATCH_STRESS_TEST/tests/test_orders.py`, `PR04_DEBUG.py`; 169 files already formatted |
| `$tracked = git ls-files -- '*.py'`; `.venv\Scripts\python.exe -m ruff check $tracked`; `.venv\Scripts\python.exe -m ruff format --check $tracked` | **PASS** — all 131 tracked Python files clean and formatted |
| `.venv\Scripts\python.exe -m mypy src` | **PASS** — `Success: no issues found in 64 source files` |
| `git diff --check` | **PASS** (exit 0) |

The unscoped Ruff failures are pre-existing untracked user artifacts, not our modified files;
they were intentionally left untouched. CI checks out tracked files only, so those untracked
fixtures would not be present in CI, but local unscoped gates are nevertheless red and are
reported honestly.

### CI matrix assessment

`.github/workflows/ci.yml` defines a matrix of `ubuntu-24.04` and `windows-latest` with Python
3.12 and 3.13, running:

1. `python -m pip install -e ".[runtime,dev]"`
2. `python -m ruff check .`
3. `python -m ruff format --check .`
4. `python -m mypy src`
5. On Linux: `docker pull python:3.12-slim` and
   `docker build --pull=false -f docker/pytest.Dockerfile -t catch-pytest:3.12 .`
6. `python -m pytest -q`
7. `python -m pip install build`, `python -m build`, `python tools/verify_distribution.py dist`

Assessment: local Windows/Python 3.12 coverage is verified; Linux runner, Docker image
pull/build, Python 3.13 runs, package build and wheel verification are **NOT RUN / unverified
locally** and cannot be inferred from local Windows results.

### Local build artifacts / checksums

No wheel or sdist was built. `python -m build` would use the PEP 517 backend requiring
`setuptools>=77` and `wheel`, neither of which is installed in `.venv` (`ModuleNotFoundError` for
both); the environment requires offline/no-install operation, so build requirements were not
installed and no network/isolated build was attempted. `tools/verify_distribution.py dist` was
therefore not run and no SHA-256 artifact checksum exists. Build verification remains a handoff
gap.

### Platform qualification summary

- Qualified locally: Windows 11 x86-64, Python 3.12.10, local trusted backend, Windows pinned-handle
  and snapshot tests, evidence benchmark and realistic fixture validation.
- Unverified locally: POSIX coverage/snapshot/Forge descriptor branches, POSIX permission/FIFO/
  control-character tests (6 non-Docker skips), Python 3.13, Linux CI, Docker daemon/image tests
  (10 Docker skips), packaged wheel/CLI distribution.
- Local file encodings: Git reports five tracked files with LF that will convert to CRLF on next
  Git touch; not a content/whitespace error (`git diff --check` clean).

---

## Changed files

Tracked files modified (35):

- Documentation: `README.md`, `docs/architecture.md`, `docs/end-to-end.md`,
  `docs/limitations.md`, `docs/scope.md`, `docs/security.md`
- Source: `src/catch/cli.py`, `src/catch/forge/writer.py`, `src/catch/mutator/engine.py`,
  `src/catch/pipeline/runner.py`, `src/catch/quickstart.py`, `src/catch/report/render.py`,
  `src/catch/runtime/backends/_snapshot.py`, `src/catch/runtime/backends/_support.py`,
  `src/catch/runtime/backends/docker.py`, `src/catch/runtime/backends/local.py`,
  `src/catch/scope/coverage.py`, `src/catch/selection/engine.py`,
  `src/catch/selection/evidence.py`, `src/catch/selection/pytest_pure.py`,
  `src/catch/sentinel/diagnostics.py`, `src/catch/testing/pytest_adapter.py`,
  `src/catch/verify/engine.py`, `src/catch/verify/models.py`
- Tests: `tests/test_forge_writer.py`, `tests/test_pipeline.py`,
  `tests/test_pytest_adapter.py`, `tests/test_pytest_docker_integration.py`,
  `tests/test_runtime_docker.py`, `tests/test_runtime_security.py`,
  `tests/test_runtime_snapshot.py`, `tests/test_scope.py`,
  `tests/test_selection_evidence.py`, `tests/test_selection_pytest_pure.py`,
  `tests/test_verify.py`

New untracked implementation/audit files:

- `src/catch/_winfs.py`
- `scripts/benchmark_evidence_lookup_pr09.py`
- `scripts/validate_mutation_pr09.py`
- `docs/phase-a-d-benchmark-results.json`
- `docs/phase-a-d-validation-results.json`
- `docs/phase-a-d-mutation-selection-benchmark.json`
- `docs/phase-a-d-engineering-report.md` (this report)
- `docs/phase-a-d-validation.md`
- `docs/phase-a-d-handoff.md`

## Phase verdicts

- **PHASE A: PASS** — implementation and local Windows verification complete; POSIX-specific
  branches are implemented but not locally runtime-verified on Windows.
- **PHASE B: PASS** — B1/B3/B4 implemented and verified locally; B2 investigation completed with
  no repository evidence able to identify/attribute the six unexplained failures (reported as
  unresolved, not fabricated).
- **PHASE C: PASS (local)** — C1 optimization, C2 realistic mutation validation and C3 reproducible
  benchmarks verified; C4 Windows verified, **Docker validation NOT RUN** (daemon unavailable).
- **PHASE D: BLOCKED** — pytest and mypy pass and tracked Python files are lint/format clean, but
  the required unscoped Ruff check/format commands exit 1 on pre-existing untracked user files;
  local build/checksums could not be produced without unavailable build requirements/installs;
  Linux, Python 3.13, CI and Docker qualification remain unverified.

See `docs/phase-a-d-validation.md` for exact commands/results and
`docs/phase-a-d-handoff.md` for residual gaps and next actions.
