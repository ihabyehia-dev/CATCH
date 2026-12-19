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
  reparse points, but there is no complete repository time, memory, or
  aggregate source-byte budget. This is not a filesystem sandbox.
- No caching, parallel analysis, project configuration, or ignore-file support
  is implemented. Source facts may vary with Python parser versions.
- No tests are generated or executed by CATCH. There is no coverage engine,
  mutation engine, local AI inference, dashboard, or database.

- Branch, exception and syntactic cyclomatic-complexity facts are available through\n  `catch metrics` and the Python API. These are not runtime branch coverage,\n  a full control-flow graph or verified exception propagation. See\n  [control-flow metrics](lens-control-flow.md).\n\n## Next priorities

1. Branch, exception and complexity facts for Python source.
2. Configuration, ignore files and explicit global analysis budgets.
2. Incremental analysis and a content-addressed cache.
3. Sandboxed baseline Runtime and structured execution results **before**
   generated test execution.
4. Language adapter contract and a second-language pilot.
5. Reproducible benchmarks and security evaluation.

The versioned envelope and local dependency graph are already implemented.
These priorities are a roadmap, not delivery or performance commitments.
