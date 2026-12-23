# Security

CATCH is an early-alpha project. The static Lens path and the explicitly invoked execution path have different trust boundaries. Phase 3 introduced runtime execution and baseline pytest/coverage integration; Phase 4 remains in development.

## Static analysis: implemented controls

Lens reads regular Python source as data, decodes it and builds AST facts. It does not deliberately import, evaluate or execute the target repository. A synthetic marker-file regression test verifies the non-execution behavior.

- Discovery avoids symlinks and reparse points below the root. Reads check path identity, reject non-regular files and use no-follow and nonblocking open flags when available.
- The default per-file limit is 2 MiB; bounded reads allow one extra byte to detect oversized input.
- File diagnostics avoid embedding absolute operating-system paths or raw source. Terminal reports escape control characters; JSON escapes non-ASCII characters while retaining decoded values.
- The static metrics path uses the same bounded source reader as analysis. Complexity and exception metrics are syntactic heuristics, not execution or safety guarantees.

## Static analysis: remaining limits

- Use a trusted CATCH installation and working directory, passing the repository path as data to the installed CLI. For Python module invocation, use `python -I -m catch` from a trusted environment. Python startup/imports may otherwise be influenced by the environment.
- Analyze stable checkouts. Path-based checks cannot eliminate filesystem races, hardlinks, bind mounts or hostile concurrent modifications. Lens is not a filesystem sandbox.
- See [discovery policy](lens-discovery.md) for entry limits. Repository-wide file-count, source-byte, AST-node and elapsed-time budgets are available in the opt-in `--format budget` analysis report. They are best effort, not a hard timeout or memory limit. Static metrics do not provide global time, memory or aggregate-byte caps. Large trees or pathological syntax may exhaust process resources; this is not guaranteed recoverable.
- Reports contain filenames and symbol names that may disclose secrets. There is no comprehensive secret detection or redaction. Trust cache contents and treat reports as potentially sensitive.
- Static facts are not proof of program correctness. Lens analysis and metrics do not run tests.

See [resource budgets](resource-budgets.md) and [control-flow metrics](lens-control-flow.md).

## Runtime: implemented controls in Phase 3

The runtime provides versioned execution contracts and separate backends.

| Boundary | Restricted Docker backend | Trusted local backend |
| --- | --- | --- |
| Authorization | Explicitly allowlisted prebuilt image | Explicit local trust required |
| Network | Disabled during execution | Host network; not isolated |
| Privilege | Non-root container execution | Host process privileges |
| Workspace | Bounded private snapshot, read-only during execution | Host execution; not a sandbox |
| Limits | CPU, memory, process-count and execution-time restrictions | Runtime execution controls do not constitute host isolation |
| Dependencies | Prepared before execution; no automatic installation | Preinstalled in the selected interpreter/environment |

Docker uses a read-only root filesystem and workspace, with runtime cleanup controls. The dedicated image tag is allowlisted but is not a cryptographic digest pin: review the base image and image build before use. Building an image may need network access; test execution does not.

The pytest adapter and Scope retain the selected backend's restrictions. The end-to-end pipeline performs non-executing analysis before the instrumented test run. Local execution must never be treated as isolated just because it uses the CATCH CLI.

See [Docker pytest integration](pytest-docker.md), [Scope](scope.md) and the [pipeline contract](end-to-end.md).

## Execution and reporting limitations

- Docker restrictions and timeouts reduce risk but do not guarantee that adversarial code is contained. Evaluate your Docker host, image provenance, runtime configuration and environment before running untrusted projects; use separate constrained infrastructure when necessary.
- Target code can cause side effects, particularly on the host under trusted local execution.
- Dependencies must be available in the selected environment; do not automatically install arbitrary packages or allow arbitrary images to make a test succeed.
- Output truncation, timeouts and infrastructure failures can make structured results incomplete. Test outcomes and coverage are separate signals.
- Test-generated reports are untrusted data. A SHA-256 Lens envelope identifies its canonical JSON analysis report, not the entire repository or an authenticated execution result.

## Future hardening

Further independent security testing, release provenance and reproducible dependencies remain development objectives. Phase 4 test selection and future AI integration must preserve these trust boundaries. Repository text, issues, generated code and output must be treated as untrusted data; future model tooling requires constrained access, reviewable changes and safeguards against leaking secrets. Prompt delimiters alone are not a security boundary.

Report suspected vulnerabilities privately through the repository's [Security page](https://github.com/ihabyehia-dev/CATCH/security) where private reporting is available. Avoid publishing exploit details, credentials or sensitive reports in public issues.
