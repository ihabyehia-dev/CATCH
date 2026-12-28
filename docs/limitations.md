# Current limitations and next milestones

CATCH is an early-alpha, Python-focused source analysis and testing platform. Phases 1–3 and the Phase 5–11 modules are implemented; Phase 4 selection remains conservative, and the literal-only prototype does not establish general pytest optimization. The Lens analyzer is non-executing, while the explicitly invoked runtime and pipeline can execute pytest and measure baseline line coverage.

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

## Phase 5–11 feature limitations

### Forge

- Only top-level synchronous Python functions with supported simple
  parameters/annotations and restricted pure bodies are handled. Decorated
  functions, async functions, varargs/kwargs, keyword-only parameters and
  dynamic constructs are reported unsupported rather than guessed.
- `type-derived` and `characterization` expected values are interpreted from the
  current implementation, not an independent specification; they may encode
  existing bugs. Every candidate requires review; passing tests is not proof of
  correctness.
- The pure-body interpreter is intentionally restricted and not full Python
  semantics. `contract` cases rely on explicit docstring examples and matching
  argument counts.
- Generation writes only under `tests/generated/`; there is no automatic
  deletion/pruning of stale generated files, and `--overwrite` is explicit.
- Writes pin the destination parent chain and verify path identity before and
  after commit, but filesystem race protection cannot be absolute against a
  hostile process with equal or higher privileges, kernel/filesystem bugs or
  non-cooperating network filesystems. Windows no-clobber writes and overwrite
  backup safety require hard-link support; unsupported volumes fail safely.
  If restoring a backup fails after a post-write check, the backup temporary
  may be retained instead of risking data loss.
- Validation executes generated tests via Runtime and therefore has all runtime
  backend limitations (trusted local or available Docker).

### Sentinel

- Diagnostics are heuristic parses of bounded pytest/coverage messages and
  tracebacks; nonstandard output, custom plugins, very long messages or
  unusual formats may be classified incompletely or as unknown/incomplete.
- Inferred explanations are suggestions, not confirmed root causes. Saved
  report comparison groups by deterministic failure keys; it is not a semantic
  historical database.
- Message/frame/item/report caps truncate very large outputs intentionally.

### Mutator

- Mutations are a conservative subset of AST operators on executable bodies;
  type annotations, decorators, defaults, module-level code and tests are not
  mutated. Unsupported constructs are counted/reported, not mutated.
- Snapshot mutation testing executes tests repeatedly and can be slow on larger
  repositories; hard budgets (`max_mutants`, `max_per_file`, `max_files`,
  timeout, collection/skipped detail caps) intentionally bound work and may
  truncate/queue remaining mutants as skipped.
- Score excludes all non-killed/survived outcomes; a high score on a tiny
  mutant set is not strong evidence of test quality. A failing baseline stops
  mutation testing with no score. Test flakiness/timeouts can affect outcomes.
- Snapshot isolation protects the original tree from CATCH's edits, but tests
  can still have external side effects (network/filesystem outside the
  snapshot) when executed through trusted local or an insufficiently restricted
  backend. Snapshot copying also has explicit byte/entry limits.
- Snapshot credential/secret exclusion is filename-based defense in depth
  (common `.env*`, package-manager/cloud credential paths, private-key
  suffixes, SSH key names, credential/secret data filenames and Terraform
  state). Arbitrarily named, encoded, inline or unusual secret files can still
  be copied; symlinks and junctions are skipped rather than followed. It is not
  a content scanner or a guarantee that snapshots contain no secrets.

### Intelligence

- AI is optional/unverified advisory assistance only. Output schema validation
  prevents malformed structure but cannot make content true or safe.
- Heuristic redaction may miss secrets or redact non-secrets; bounded context
  truncates large inputs. Source transmission requires explicit authorization,
  but report context for context-based tasks is sent after redaction/bounding.
- `FakeProvider` is deterministic placeholder data, not real inference.
  `OllamaProvider` streaming is disabled, results are not cached, and no
  multi-provider orchestration/agent tools exist.
- Prompt delimiters and system instructions are not security boundaries.
  Do not send untrusted/sensitive data to remote hosts.

### Verify and reporting

- Verification orchestrates existing stages and gates; it does not prove all
  defects are found or replace CI/review. Optional coverage is line coverage
  only (not branch/path), and coverage/mutation scores can be incomplete or
  unavailable; missing evidence never passes a gate.
- Default coverage source detection is a heuristic over common Python layouts
  (`src/`, root packages, top-level production modules). Nonstandard layouts
  may need an explicit `--source`; explicit overrides are not filtered to hide
  test files.
- Selection integration is fail-closed and uses conservative Git impact logic;
  it is not proof that excluded tests are safe. Without Git, selection reports
  infrastructure error and CLI exit 5.
- AI stages are advisory and excluded from overall status by design.
- HTML/terminal reports are local static artifacts, not a hosted web dashboard
  with authentication/database/persistence. HTML preview truncates large data,
  escaping is applied to displayed fields, and report files are bounded to 16
  MB; report I/O checks symlinks/types but is not a defense against hostile
  concurrent filesystem races.
- Terminal/HTML outputs are intended for human review; automation should use
  versioned JSON with explicit statuses.

## Next milestones

- Validate Docker-backed integration and the full CI platform/Python matrix.
- Evaluate real Ollama models and redaction limits in a controlled environment.
- Extend language adapters and independently evaluate isolation and security.
- Benchmark representative real repositories before making performance claims.

Native extensions, a hosted graphical dashboard and report persistence remain future work. No production-readiness or comprehensive security claim is made.
