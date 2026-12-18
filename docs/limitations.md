# Limitations and Phase 2 recommendations

Phase 1 analyzes .py files only. It does not resolve imports, produce a call
graph, infer types, collect assignments, compute complexity or model runtime
behavior. It recognizes tests by documented filename and directory rules;
nonstandard test layouts may be misclassified. AST parsing alone does not
establish that the source would compile or execute.

There is no cache, parallelism, project configuration or ignore file. Reports
are text or JSON; no dashboard, database or AI inference exists. No tests are
generated or executed by CATCH. Read limits are per file; no complete repository execution or memory budget exists. See [discovery](lens-discovery.md) and [security](security.md).

## Next priorities

1. Shared versioned result envelope and content hashing.
2. Repository import resolution and module dependency graph.
3. Branch, exception and complexity facts.
4. Configuration, ignore files and explicit global budgets.
5. Incremental analysis and a content-addressed cache.
6. Sandboxed Runtime and result schema before test generation.
7. Language adapter contract (Python reference, then Java pilot).
8. Reproducible benchmark harness with hardware, revisions and tool versions.

This is a roadmap, not a performance or delivery guarantee.
