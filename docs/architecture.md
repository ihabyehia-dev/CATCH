# Architecture

CATCH implements a deterministic, non-executing Python Lens pipeline, including the Phase 2A dependency API and versioned report envelopes. Test execution and AI modules remain design intent.

## Package layout

```text
src/catch/
  __init__.py       public API and version
  __main__.py       module entry point
  cli.py            argument parsing and rendering
  errors.py         typed repository errors
  lens/
    __init__.py     public Lens API
    models.py       immutable result types and JSON projection
    discovery.py    path validation, ignore rules, discovery
    parser.py       bounded source reading, decoding and AST facts
    analyzer.py     orchestration, classification and statistics
    modules.py      deterministic Python module indexing
    imports.py      conservative repository-local import resolution
    dependencies.py dependency analysis orchestration
    graph.py        confirmed and possible dependency graph edges
    circular.py     iterative SCC and circular dependency groups
    envelope.py     versioned canonical JSON report digest\n    control_flow.py  static branches, exception facts and complexity\n    flow_repository.py bounded repository-wide control-flow reporting
```

## Pipeline

1. Validate and resolve an existing root directory.
2. Discover regular files with the exact suffix `.py`, sorting relative paths.
3. Read bounded bytes, detect PEP 263 encoding and parse the syntax tree.
4. Extract functions, nested and async definitions, classes, directly defined
   methods and syntactic imports (one entry per imported name).
5. Classify files, aggregate counters and produce an immutable result.
6. Optionally build a module index, resolve local imports, construct a dependency
   graph and compute cyclic SCC groups through `analyze_dependencies`.
7. Optionally wrap the base analysis report in a SHA-256 versioned envelope.
   The digest covers serialized report facts, not raw source contents.

`catch.lens.analyze_repository(root, options=...)` returns a
`RepositoryAnalysis`; an invalid root raises `InvalidRepositoryError`.
Per-file failures become diagnostics, with useful facts from other files retained.

## Result contract

| Type | Fields |
| --- | --- |
| RepositoryAnalysis | root, files, skipped_paths, diagnostics, statistics |
| RepositoryStatistics | file/source/test/line/function/class/import/diagnostic/skipped counts |
| SourceFile | path, kind, line_count, functions, classes, imports, diagnostics |
| FunctionInfo | name, qualified_name, line, end_line, is_async |
| ClassInfo | name, qualified_name, line, end_line, methods |
| ImportInfo | module, name, alias, level, line, end_line; derived qualified_name and bound_name |
| Diagnostic | category, message, path, line, column |

Frozen dataclasses use explicit serialization with schema version 1. Paths are
relative POSIX strings, root is ".", and JSON has sorted keys, no timestamps,
durations or host identifiers. Repeated runs on an unchanged tree with the same
parser version and platform behavior are deterministic. Python-version parsing
differences and filesystem permissions can affect results.

Qualified names are lexical dotted paths, not resolved runtime symbols.
Methods appear in the file's functions and the class's methods; the aggregate
function count does not count the same method twice. Class methods inside an
immediate conditional block are not included in the direct-method list.
Line counts use Python's splitlines semantics, including comments and blanks.

## Discovery policy

Ignored directory names: .git, .hg, .svn, .tox, .nox, .venv, venv, env,
node_modules, __pycache__, .mypy_cache, .pytest_cache, .ruff_cache, build, dist,
.idea, .vscode, site-packages; also *.egg-info. The root itself is not ignored.
Symlinks and Windows reparse points below the root are skipped and reported.
The user-specified root is resolved deliberately. Only regular files are read.
DiscoveryOptions allows alternative ignore rules and per-file byte limits.
The default maximum is 2 MiB, enforced on actual reads as well as initial size.
See [security](security.md) for limitations with concurrent filesystem changes.

A file is classified as test if its name starts with test_ and ends with .py,
ends with _test.py, is conftest.py, or any parent component is tests, test or
testing. A top-level testing.py remains source.

## Additional implemented interfaces

- `catch.lens.analyze_dependencies(root)` returns repository facts, a module
  index, import resolutions, a dependency graph, and SCC groups. Possible edges
  are not promoted to confirmed edges; see [dependency analysis](lens-dependencies.md).
- `catch.lens.envelope.AnalysisEnvelope.from_analysis(analysis)` wraps a base
  `RepositoryAnalysis` with a deterministic digest and a verification method.
  The CLI exposes this as `catch analyze PATH --format envelope`.
- The existing v1 `RepositoryAnalysis.to_dict()` format remains unchanged.

- `catch.lens.analyze_control_flow(source, threshold=10)` and\n  `analyze_repository_control_flow(root, threshold=10)` expose Phase 2B\n  facts separately from the unchanged base v1 analysis schema.\n  See [control-flow metrics](lens-control-flow.md).\n\n## Planned modules

| Module | Responsibility |
| --- | --- |
| Forge | Candidate test generation |
| Runtime | Isolated execution and structured results |
| Scope | Line/branch coverage and gaps |
| Mutator | Controlled mutations and detection |
| Sentinel | Failure and boundary investigation |
| Verify | Validate test meaning and reproducibility |
| Intelligence | Evidence-backed explanation |

Future extension points include a language adapter contract (Python, then
Java), a provider-independent inference interface, optional Rust acceleration
after profiling, a FastAPI/React dashboard, and a policy-driven sandbox.
None of these extensions are implemented in this phase.
