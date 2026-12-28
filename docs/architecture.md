# Architecture

CATCH is a Python-first, local-first analysis and testing platform. Phases 1–3 and the Phase 5–11 feature modules are implemented: Lens source intelligence, Runtime execution, structured pytest integration, Scope baseline line coverage, conservative Phase 4 selection, Forge, Sentinel, Mutator, Intelligence, Verify and reporting. Phase 4 optimized selection remains deliberately limited and fail-closed.

## Component flow

```mermaid
flowchart TD
    A["Python project"] --> L["Lens: static analysis"]
    A --> S["Scope: instrumented pytest"]
    S --> R["Runtime backend"]
    R --> T["Test outcomes + line coverage"]
    L --> P["Pipeline: versioned report"]
    T --> P
```

Lens never needs to execute target code. The pipeline invokes static analysis and one instrumented pytest run through Scope, using its structured outcomes rather than executing tests a second time.

## Package organization

The following layout identifies responsibilities rather than exhaustively listing every internal file.

| Area | Responsibility |
| --- | --- |
| `src/catch/` | Public Python package, CLI entry points, error contracts |
| `src/catch/lens/` | Discovery, parser, immutable models, repository analysis, dependencies, graph/cycles, envelopes, metrics and caching |
| `src/catch/runtime/` | Execution contracts, execution backends, workspace snapshots and resource controls |
| `src/catch/testing/` | Structured pytest adapter |
| `src/catch/scope/` | Baseline Python line coverage and test outcomes |
| Pipeline orchestration | Integrates Lens, Scope and runtime outcomes; exposed by `catch run` |
| `docker/` | Prebuilt execution image definitions |
| `tests/` | Regression and integration tests |
| `docs/` | Contracts, engineering decisions, security boundaries and development guides |

## Lens pipeline

1. Resolve and validate the project root.
2. Discover regular files with the exact `.py` suffix in deterministic relative-path order.
3. Read bounded bytes, detect PEP 263 encoding and parse an AST.
4. Extract functions (including nested and async definitions), classes, directly defined methods and syntactic imports, with one entry per imported name.
5. Classify files, aggregate counts and produce immutable results.
6. Optionally build a module index, resolve conservative local imports and compute cyclic strongly connected component (SCC) groups with `analyze_dependencies`.
7. Optionally serialize the base analysis into a versioned SHA-256 report envelope.

`catch.lens.analyze_repository(root, options=...)` returns a `RepositoryAnalysis`. Invalid roots raise `InvalidRepositoryError`; per-file failures produce diagnostics while preserving useful facts from other files.

### Lens result contracts

| Type | Fields |
| --- | --- |
| RepositoryAnalysis | root, files, skipped_paths, diagnostics, statistics |
| RepositoryStatistics | file, source, test, line, function, class, import, diagnostic and skipped counts |
| SourceFile | path, kind, line_count, functions, classes, imports, diagnostics |
| FunctionInfo | name, qualified_name, line, end_line, is_async |
| ClassInfo | name, qualified_name, line, end_line, methods |
| ImportInfo | module, name, alias, level, line, end_line; derived qualified_name and bound_name |
| Diagnostic | category, message, path, line, column |

Frozen dataclasses serialize explicitly with schema version 1. The base report uses relative POSIX paths, the root marker ".", sorted JSON keys and no timestamps, durations or host identifiers. Given an unchanged tree, parser version and platform behavior, results are deterministic. Permissions and parser differences can affect results.

Qualified names are lexical, not resolved runtime symbols. Method definitions appear in both the file-level functions and class methods, but the aggregate function count does not double-count them. Class methods immediately inside a conditional block are excluded from the direct-method list. Line counts follow Python splitlines semantics, including comments and blanks.

Refer to [Lens schema](lens-schema.md), [parser](lens-parser.md) and [repository analysis](lens-analysis.md).

### Discovery policy

Default ignored directories include `.git`, `.hg`, `.svn`, `.tox`, `.nox`, `.venv`, `venv`, `env`, `node_modules`, `__pycache__`, `.mypy_cache`, `.pytest_cache`, `.ruff_cache`, `build`, `dist`, `.idea`, `.vscode`, `site-packages` and `*.egg-info`. The root itself is not ignored. Symlinks and Windows reparse points below the root are skipped; the requested root is resolved deliberately. Only regular files are read. The default per-file limit is 2 MiB, enforced on actual reads as well as initial size.

Test classification identifies `test_*.py`, `*_test.py`, `conftest.py`, or files with a parent component named `tests`, `test` or `testing`. A top-level `testing.py` remains source.

See [discovery](lens-discovery.md), [configuration](configuration.md), [resource budgets](resource-budgets.md) and [security](security.md).

### Additional Lens interfaces

- `catch.lens.analyze_dependencies(root)` returns repository facts, module index, import resolutions, graph edges and SCC groups. Confirmed and possible edges remain distinct. See [dependency analysis](lens-dependencies.md).
- `catch.lens.envelope.AnalysisEnvelope.from_analysis(analysis)` provides a deterministic digest and verification method for the base report. The CLI exposes `catch analyze PATH --format envelope`. The digest covers report facts rather than raw source bytes; the existing v1 base report contract is unchanged.
- `catch.lens.analyze_control_flow(source, threshold=10)` and `analyze_repository_control_flow(root, threshold=10)` provide static flow and complexity facts independently of the base v1 report. See [control-flow metrics](lens-control-flow.md).
- Validated configuration, best-effort budget reports and bounded persistent syntax caching are available. Cache use is opt-in for analysis and metrics; budget reports are uncached.

## Phase 3: Runtime, pytest and coverage

Runtime separates execution requests, budgets and results from backend implementation. Versioned contracts allow structured reporting independently of the selected backend.

- **Trusted local:** runs target code on the host with explicit trust authorization; not a sandbox.
- **Restricted Docker:** uses an allowlisted prebuilt image, bounded private snapshots, read-only workspace, disabled execution networking, non-root execution and resource restrictions. Snapshots skip links/reparse points and common credential/secret files by filename, with documented best-effort limits.
- **Pytest adapter:** invokes pytest through the selected runtime and returns structured case outcomes.
- **Scope:** collects statement/line coverage with coverage.py and structured test outcomes in one instrumented run. By default it auto-detects production source roots (`src/`, root packages or top-level production modules) while excluding test files; an explicit source override is honored. It reports the resolved sources and per-file executable, missing and covered lines; incomplete or empty coverage can have null percentages.
- **Pipeline:** `catch run PATH` integrates Lens and Scope results into a versioned JSON report. It records stage errors, completeness and test success separately and retains partial evidence when possible.

Coverage is not a measure of test correctness. A test failure can coexist with a complete coverage report. Project dependencies must exist before execution; no automatic install occurs. See [pytest integration](pytest-integration.md), [Docker setup](pytest-docker.md), [Scope](scope.md), [end-to-end pipeline](end-to-end.md) and [security](security.md).

## Phase 5-11 module architecture

### Forge (`catch.forge`)

`generate_module(root, module)` reads a bounded source file, parses it without
importing it, and classifies candidates as `contract` (docstring examples),
`type-derived` (annotation-guided inputs + restricted pure-body interpreter) or
`characterization` (defaults/comparison boundaries + current implementation).
It rejects unsafe paths, reports unsupported functions explicitly, and outputs
a deterministic module text whose target is loaded via
`importlib.util.spec_from_file_location`. `write_generated` and
`validate_generated` keep writes under `tests/generated/`, atomic, collision
aware, pinned to validated parent directories with symlink/junction rejection,
backup/restore on explicit overwrite, and optionally validated through the
existing Runtime/pytest adapter.

### Sentinel (`catch.sentinel`)

`build_diagnostic_report` converts observed execution facts and per-test
messages into bounded `DiagnosticItem`, `DiagnosticGroup` and bounded traceback
frames. Categories are assertion, runtime, import, collection, timeout, process
crash, infrastructure and incomplete report. `observed` facts and `inferred`
explanations are separate fields. Reports are versioned, safely saved/loaded,
text-rendered and compared by group key.

### Mutator (`catch.mutator`)

`collect_mutants` walks executable bodies only and produces stable `MutantSpec`
records for arithmetic/comparison/boolean/conditional/constant/return-value
operators. `run_mutation` first runs a green baseline, then evaluates bounded
mutants inside disposable `workspace_snapshot` copies through Runtime's pytest
adapter. It verifies syntax/AST change, classifies outcomes, computes
`100 * killed / (killed + survived)`, and hash-checks original files before and
after. No original source file is edited.

### Intelligence (`catch.intelligence`)

`AIProvider` is a small protocol. `FakeProvider` returns deterministic validated
placeholders offline. `OllamaProvider` uses only the standard library HTTP
client, defaults to loopback (`http://127.0.0.1:11434`), blocks redirects,
caps responses at 1 MiB and requires explicit `allow_remote=True` for non-
loopback hosts. `run_ai_task` constructs a delimited prompt with bounded,
heuristically redacted data, requires explicit source transmission, parses
strict JSON and validates it against a task-specific schema. Model output is
always `status="unverified-suggestion"`, `verified=False`, and never executed
or applied.

### Verify (`catch.verify`)

`run_verification` orchestrates enabled stages in dependency order: analysis,
discovery, optional selection, optional generated-tests, execution, diagnostics,
optional coverage, optional mutation and optional advisory AI. Stage results
use `passed`, `failed`, `skipped`, `unsupported`, `inconclusive` or
`infrastructure-error`; overall uses `passed`, `failed`, `inconclusive` or
`infrastructure-error`. Gates cover test failures, collection errors, optional
coverage/mutation thresholds, infrastructure errors and optional completion
(all enabled non-AI stages conclusive). Missing evidence fails the
corresponding gate. Selection Git/infrastructure failures are
`infrastructure-error`; execution remains fail-closed on full suite rather than
hiding a selection error.

### Report (`catch.report`)

`terminal_report` and `html_report` validate the versioned report shape first.
HTML is a single standalone, script-free, escaped document with responsive CSS,
dark-mode support, bounded data previews and honest unavailable-data messages.
`write_text_file` and `read_report_file` enforce atomic writes, size limits and
symlink/type checks; no server or database is required.

Additional language adapters, Rust acceleration, a hosted web dashboard and persistent report database remain future directions. Scope provides line coverage only; branch coverage remains future work. Development decisions are recorded in [decisions.md](decisions.md).
