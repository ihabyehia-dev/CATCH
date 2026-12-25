# Phase 5–11 acceptance record

This record maps the requested Phase 5–11 outcomes to implemented behavior and
local evidence. It distinguishes verified local behavior from items that could
not be validated in this environment.

Status legend: **Verified** = implemented and locally exercised; **Verified
with limits** = implemented and locally verified, but only on the available
platform/provider path; **Unverified here** = code exists but the required
environment was unavailable.

## Cross-phase requirements

| Requirement | Status | Evidence |
| --- | --- | --- |
| Reuse Lens, Runtime backends, pytest adapter and coverage runner; no duplicate execution engine | Verified | `forge/writer.py`, `mutator/engine.py`, `verify/engine.py` call `run_pytest`/`run_coverage` and `ExecutionBackend`; `tests/test_forge.py`, `test_mutator.py`, `test_verify.py` exercise integration |
| Preserve zero mandatory runtime dependencies and Python >=3.12 | Verified | `pyproject.toml` has `dependencies = []`, `requires-python = ">=3.12"`; standard-library imports only in source |
| Local execution requires explicit `--trust-local` | Verified | CLI tests for fake/local authorization; `test_forge_validation_requires_existing_file_and_trust`, `test_mutator.py`, `test_verify.py`, `test_cli_phases.py` |
| Deterministic outputs and safe filesystem handling | Verified | No timestamps/durations in reports; deterministic ID/order tests in Forge/Sentinel/Mutator/Intelligence/Verify; traversal/symlink/oversize tests |
| Do not modify production source during analysis/mutation | Verified | Mutator checks before/after SHA-256 and snapshot cleanup; Forge only writes under `tests/generated/` with explicit `--write` |
| Honest reporting of uncertainty and unavailable evidence | Verified | `overall`/stage statuses, completion/infrastructure gates, missing-data HTML tests, final report limitations |

## Phase 5 — Forge

| Acceptance item | Status | Evidence |
| --- | --- | --- |
| Deterministic pytest candidate generation | Verified | `generate_module`; `tests/test_forge.py::test_forge_generation_is_deterministic_and_inputs_cover_boundaries` |
| Contract vs type-derived vs characterization distinction | Verified | `TestKind`; `test_forge_distinguishes_contract_type_and_characterization` |
| Explicit preview/write/collision/syntax validation | Verified | `destination_status`, `write_generated`, `validate_generated`; `test_forge_write_collision_overwrite_and_validation_integration`, CLI collision tests |
| Unsafe paths/symlinks/oversize/encoding rejected | Verified | `test_forge_rejects_unsafe_or_invalid_paths_and_oversize_input`, `test_forge_rejects_invalid_source_encoding`, `test_forge_blocks_symlink_destination_components` |
| Optional Runtime validation only through existing backend | Verified | `validate_generated`; local backend policy behavior tested and CLI gating tested |
| CLI `catch forge` | Verified | `test_forge_cli_preview_write_collision_validate_and_exit_codes` |

## Phase 6 — Sentinel

| Acceptance item | Status | Evidence |
| --- | --- | --- |
| Structured pytest diagnostics | Verified | `build_diagnostic_report`, `ingest_pytest_result`, `ingest_coverage_result` |
| Assertion/runtime/import/collection/timeout/crash/infra/incomplete categories | Verified | `FailureCategory`; `test_sentinel_categorizes_assertion_runtime_import_and_collection_errors`, `test_sentinel_handles_timeout_infrastructure_crash_and_incomplete_reports` |
| Tracebacks, locations and grouping | Verified | `_parse_message`, `_build_groups`; real-pytest integration test `test_sentinel_integrates_with_real_pytest_results` |
| Observed facts separated from inferred explanations | Verified | `DiagnosticItem.observed`/`inferred`; `test_sentinel_keeps_observed_facts_distinct_from_inferences` |
| Report comparison | Verified | `compare_reports`; `test_sentinel_groups_equivalent_failures_and_compares_reports`, CLI comparison tests |
| Malformed input safety | Verified | `load_report` strict validation; parametrized malformed payload tests and CLI bad-compare test |
| CLI `catch sentinel` | Verified | JSON/text/save/compare/exit-code tests |

## Phase 7 — Mutator

| Acceptance item | Status | Evidence |
| --- | --- | --- |
| Real AST mutation operators | Verified | `collect_mutants`, `apply_mutant`; operator coverage test `test_collect_mutants_covers_all_operators_with_stable_ids` |
| Conservative scope/limits | Verified | Executable body collection, skipped constructs, bounded collection tests |
| Isolated snapshots and untouched original source | Verified | `workspace_snapshot` usage; `run_mutation` SHA-256 preservation check; `test_run_mutation_kills_mutants_and_never_modifies_original` |
| Outcome classification and precise score denominator | Verified | `MutantStatus`, `SCORE_DEFINITION`; score/budget test and timed-out/execution-error exclusion test |
| Baseline must pass before mutation testing | Verified | `test_run_mutation_stops_when_baseline_is_not_green`; CLI baseline-failure test |
| No-change mutation marked invalid | Verified | `test_run_mutation_marks_no_change_mutation_invalid` |
| CLI `catch mutate` | Verified | `test_mutate_cli_success_baseline_failure_and_exit_codes` |

## Phase 8 — Intelligence

| Acceptance item | Status | Evidence |
| --- | --- | --- |
| Provider abstraction and deterministic fake provider | Verified | `AIProvider`, `FakeProvider`; every task supported and deterministic tests |
| Standard-library local Ollama-compatible adapter | Verified with limits | `OllamaProvider` tested against local loopback mock HTTP server; live Ollama was unavailable |
| Strict task schemas and untrusted-output handling | Verified | `validate_response`, `run_ai_task`; schema tests for all tasks, malformed/oversized response tests |
| Source transmission explicit and bounded | Verified | `transmit_source` check; CLI `--allow-source-transmission` tests; redaction/bounding test |
| Local-only default, remote opt-in, redirect blocking and size limits | Verified | `test_ollama_provider_configuration_is_local_only_by_default`, `test_ollama_provider_handles_errors_without_redirects`, CLI remote-host rejection test |
| No automatic execution/application of model output | Verified | Results are `unverified-suggestion`; no execution path in Intelligence or Verify AI stage |
| CLI `catch ai` | Verified | Source/context/transmission/fake/invalid-output tests |

## Phase 9 — Verify

| Acceptance item | Status | Evidence |
| --- | --- | --- |
| Unified staged orchestration and dependencies | Verified | `run_verification`; `test_default_verification_passes_and_produces_dashboard_ready_report`, dependency-skip tests |
| Stage/overall status taxonomy | Verified | `StageStatus`, `OverallStatus`; failing/incomplete/infrastructure tests |
| Configurable quality gates | Verified | `_compute_gates`; coverage/mutation threshold tests; CLI gate test |
| Fail-closed selection and infrastructure semantics | Verified | `test_selection_without_git_is_an_infrastructure_error_not_a_hidden_pass`, CLI exit-5 test |
| AI advisory never changes overall status | Verified | `test_ai_stage_is_advisory_unverified_and_never_changes_overall` |
| Meaningful CLI exit codes | Verified | 0 pass, 2 usage, 3 invalid path, 4 diagnostics/failed, 5 infrastructure; `test_verify_cli_returns_diagnostics_and_infrastructure_exit_codes` |

## Phase 10 — Dashboard/reporting

| Acceptance item | Status | Evidence |
| --- | --- | --- |
| Terminal, JSON and standalone HTML reports | Verified | `terminal_report`, `html_report`, CLI `catch report` tests |
| Escaping and script-free HTML | Verified | `test_html_report_escapes_all_untrusted_fields_and_has_no_scripts`, HTML escaping in Verify CLI test |
| Honest missing/incomplete data | Verified | `test_html_report_renders_observed_evidence_and_honest_missing_data` |
| Real comparisons/data only; no fabricated metrics | Verified | Renderers show unavailable coverage/mutation when data absent; no recomputation of missing percentages |
| Safe bounded report I/O | Verified | `test_write_and_read_report_roundtrip_and_validation`, unsafe-output, size-limit and malformed-input tests |

## Phase 11 — Release

| Acceptance item | Status | Evidence |
| --- | --- | --- |
| Security regression tests | Verified | Path traversal, symlink, malformed JSON/types, control characters, HTML escaping, secret redaction, source-transmission consent, remote host rejection, redirects, local trust gating and oversized inputs across `tests/test_*.py` |
| Reproducible real benchmarks | Verified | `tools/benchmark_phase5_11.py --iterations 3` produced `tools/phase5-11-benchmark.json` on the recorded host |
| Packaging validation (wheel/sdist/install) | Verified locally | Wheel and sdist built offline using locally cached `setuptools>=77`/`wheel`; fresh-venv wheel verification via `tools/verify_distribution.py`; fresh-venv sdist install and import/CLI smoke check (see final report) |
| Documentation updates | Verified | README, architecture, security, limitations, development, distribution verification, configuration, end-to-end and progress/acceptance/final-report documents updated |
| Full local quality gates | Verified | Ruff check, Ruff format check, strict mypy and full pytest pass after final edits |
| Docker-backed validation | Unverified here | Docker engine unavailable; pre-existing Docker tests skip locally |
| Live Ollama inference | Unverified here | No live model/server used; deterministic fake provider and local HTTP mock verified |
| CI matrix / publish / deploy | Not run by design | Local-only instruction; no commit, push, publication or deployment performed |

## Exact local gate commands and results

```text
.venv\Scripts\python.exe -m ruff check .
All checks passed!

.venv\Scripts\python.exe -m ruff format --check .
129 files already formatted

.venv\Scripts\python.exe -m mypy src
Success: no issues found in 59 source files

.venv\Scripts\python.exe -m pytest -q
413 passed, 16 skipped in 43.88s
```
