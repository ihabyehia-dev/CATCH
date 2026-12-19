# Current limitations and next milestones

CATCH is an early-alpha, Python-only static analyzer, **not** a test execution
engine. The current Lens pipeline discovers and parses Python source without
deliberately importing or executing the analyzed code.

## Implemented, with important limitations

- Python module indexing, conservative repository-local import resolution,
  confirmed and possible dependency edges, and cyclic strongly connected
  component (SCC) groups are implemented in the **Python API**.
  See [Lens dependencies](lens-dependencies.md). These are not yet available
  as a dedicated dependency-graph CLI command.
- An unresolved local import is not necessarily broken: standard-library and
  third-party imports may not exist in the local module index. Dynamic imports,
  conditional behavior, runtime import hooks, and changes to `sys.path` cannot
  be resolved reliably from syntax alone.
- `catch analyze` offers text, versioned JSON, and a SHA-256 envelope format.
  The envelope hashes the canonical serialized analysis report, **not raw
  source bytes**; it is neither a signature nor a complete-tree integrity check.
- AST parsing does not prove source correctness or runtime behavior. Test
  discovery is based on documented naming rules, so unconventional layouts
  may be classified incorrectly.
- Discovery uses per-file read limits and avoids following symlinks and
  reparse points. Project configuration, ignore patterns and opt-in
  repository-wide budgets (`catch analyze --format budget`) are implemented;
  see [configuration](configuration.md) and
  [resource budgets](resource-budgets.md). Budgets are best effort: the
  AST-node ceiling is not a memory cap and the time ceiling is not a hard
  timeout. This is not a filesystem sandbox.
- A versioned, bounded persistent syntax cache (`catch.lens.cache.AnalysisCache`)
  exists as a library component with tests, but it is **not yet wired into
  `catch analyze` or `catch metrics`**. Parallel analysis is not implemented.
  Source facts may vary with Python parser versions.
- No tests are generated or executed by CATCH. There is no coverage engine,
  mutation engine, local AI inference, dashboard, or database.

- Branch, exception and syntactic cyclomatic-complexity facts are available
  through `catch metrics` and the Python API. These are not runtime branch
  coverage, a full control-flow graph or verified exception propagation. See
  [control-flow metrics](lens-control-flow.md).

## Next priorities

1. Wire the persistent cache into the analysis pipeline and CLI
   (incremental analysis).
2. Sandboxed baseline Runtime and structured execution results **before**
   generated test execution.
3. Language adapter contract and a second-language pilot.
4. Reproducible benchmarks and security evaluation.

Already delivered in Phase 2: branch, exception and complexity facts;
configuration and ignore files; opt-in repository-wide budgets; and the
persistent cache component.

The versioned envelope and local dependency graph are already implemented.
These priorities are a roadmap, not delivery or performance commitments.
