# Architecture

CATCH is a Python-first, local-first analysis and testing platform. Phases 1–3 are merged into `main`: Lens source intelligence, Runtime execution, structured pytest integration, Scope baseline line coverage and a unified pipeline. Phase 4 intelligent test selection is under development, not merged.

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
- **Restricted Docker:** uses an allowlisted prebuilt image, bounded private snapshots, read-only workspace, disabled execution networking, non-root execution and resource restrictions.
- **Pytest adapter:** invokes pytest through the selected runtime and returns structured case outcomes.
- **Scope:** collects statement/line coverage with coverage.py and structured test outcomes in one instrumented run. It reports per-file executable, missing and covered lines; incomplete or empty coverage can have null percentages.
- **Pipeline:** `catch run PATH` integrates Lens and Scope results into a versioned JSON report. It records stage errors, completeness and test success separately and retains partial evidence when possible.

Coverage is not a measure of test correctness. A test failure can coexist with a complete coverage report. Project dependencies must exist before execution; no automatic install occurs. See [pytest integration](pytest-integration.md), [Docker setup](pytest-docker.md), [Scope](scope.md), [end-to-end pipeline](end-to-end.md) and [security](security.md).

## Planned and in-development modules

| Component | Status | Responsibility |
| --- | --- | --- |
| Intelligent test selection | Phase 4, in development | Select relevant existing tests |
| Forge | Planned | Generate candidate tests |
| Mutator | Planned | Controlled mutations and detection |
| Sentinel | Planned | Failure and boundary investigation |
| Verify | Planned | Validate tests and reproducibility |
| Intelligence | Planned | Evidence-backed explanations |

Additional language adapters, local inference, potential Rust acceleration, a web API and dashboard are future directions, not implemented capabilities. Scope currently provides line coverage only; branch coverage remains future work. Development decisions are recorded in [decisions.md](decisions.md).
