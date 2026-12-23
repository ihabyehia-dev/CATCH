# Current limitations and next milestones

CATCH is an early-alpha, Python-focused source analysis and testing platform. Phases 1–3 are merged into `main`; Phase 4 (intelligent test selection) is under development on a separate branch. The Lens analyzer is non-executing, while the explicitly invoked runtime and pipeline can execute pytest and measure baseline line coverage.

## Source analysis (Lens)

- Module indexing, conservative local import resolution, confirmed and possible dependency edges, and strongly connected component (SCC) groups are available through the Python API, not a dedicated dependency CLI command. See [Lens dependencies](lens-dependencies.md).
- An unresolved local import is not necessarily broken. External packages and standard-library modules may be absent from the local index. Runtime import hooks, dynamic imports and changes to `sys.path` cannot reliably be resolved statically.
- The analysis CLI provides text, versioned JSON and SHA-256 envelopes. The digest covers the canonical report rather than the raw repository bytes; it is not a signature or complete-tree integrity check.
- AST parsing does not prove code correctness or runtime behavior. Naming-based test classification may misclassify unconventional projects.
- Discovery uses per-file limits and avoids symlinks and reparse points below the root. Configuration, ignore patterns and optional repository-wide budgets are available; see [configuration](configuration.md) and [resource budgets](resource-budgets.md). Budgets are best effort, not a hard wall-clock deadline, memory cap or filesystem sandbox.
- Bounded persistent syntax caching is opt-in with `--cache-dir` on `catch analyze` and `catch metrics`. Budget reports remain uncached. Cache contents must be trusted; source facts can vary with parser versions. Parallel analysis is not currently implemented.
- Static branch, exception and syntactic complexity facts are available through the metrics CLI and Python API. They are not runtime branch coverage, complete control-flow graphs or verified exception propagation. See [control-flow metrics](lens-control-flow.md).

## Runtime, pytest and Scope

- Execution is explicit. Trusted local execution runs code on the host, requires authorization and is not a sandbox.
- Docker execution requires an available Linux-container Docker engine and an explicitly allowlisted, prebuilt image. Network, privilege, workspace and execution resource restrictions reduce risk but do not guarantee containment.
- Dependencies are not installed automatically during test execution. The selected environment must already contain the required project dependencies, pytest and coverage instrumentation where applicable.
- Current coverage measures Python statements/lines, not branches, paths, subprocesses or other languages. Coverage may omit unexecuted files when the source selection is not discoverable; percentages may be null if no executable lines exist or a report is incomplete.
- Timeouts, infrastructure errors, missing dependencies, truncated output and malformed reports can prevent complete results. Failing assertions can coexist with complete coverage; inspect execution outcomes independently of coverage.
- The unified pipeline preserves available partial evidence when a stage fails and does not repeat pytest solely to collect coverage. Its reports are not cryptographic attestations.
- Tests and imports can have side effects. Treat repository code and its outputs as untrusted; see [security](security.md).

See also [pytest integration](pytest-integration.md), [Docker execution](pytest-docker.md), [Scope](scope.md) and the [end-to-end pipeline](end-to-end.md).

## Next milestones

- Phase 4: intelligent test selection (in development, not merged).
- Local AI inference, targeted test generation and validation.
- Mutation testing, broader failure investigation and advanced coverage.
- Language adapter exploration and additional target languages.
- Reproducible performance benchmarks, further security evaluation and developer experience improvements.

Native extensions, a graphical dashboard and persistence beyond the existing syntax cache remain future work. No production-readiness, comprehensive security, or performance claim is made. Milestones are development goals, not delivery commitments.
