# Security

## Implemented

Lens reads regular Python source files, decodes them and constructs ASTs. It
does not deliberately import, evaluate or execute the analyzed repository.
The runtime has no third-party dependencies or network client.
A synthetic marker-file test verifies the no-execution behavior.

Discovery skips symlinks and reparse points; reads recheck path identity,
reject non-regular files, use no-follow and nonblocking open flags where
available, and read at most the configured byte limit plus one byte. The
default limit is 2 MiB. File errors use generic messages instead of embedding
absolute OS paths or raw source. Terminal text escapes control characters.
JSON escapes non-ASCII characters and preserves the decoded strings.

## Limits and safe usage

- Use a trusted installation and working directory, and pass the target path
  to the installed CLI. For module invocation use python -I -m catch.
  Python startup and imports can be influenced by the environment otherwise.
- Analyze a stable checkout. Pure path-based checks cannot prevent all
  filesystem races, bind mounts, hardlinks or hostile concurrent writes.
  This is not a filesystem sandbox; use a separate constrained environment
  for adversarial inputs.
- See [discovery policy](lens-discovery.md) for entry limits. Repository-wide
  source-byte, file-count, AST-node and elapsed-time budgets are available only
  in the opt-in `--format budget` report ([resource budgets](resource-budgets.md));
  the default analysis has none. None is a memory cap or a hard timeout, so an
  enormous tree or pathological AST can still exhaust resources. Python parser
  recursion errors are diagnosed; process-level exhaustion is not guaranteed
  recoverable.
- Source text is not copied wholesale to reports, but filenames and symbol
  names are untrusted and can contain secrets. Treat reports as sensitive;
  no secret detector or comprehensive redaction is implemented.
- Syntax facts do not establish code correctness. No automatic test execution.

## Future requirements (not implemented)

Runtime must execute untrusted tests inside a least-privilege isolated
environment with resource, process, disk and wall-clock limits; read-only source
where possible, dedicated writable outputs, no network by default, environment
allowlists and whole-process cleanup. The orchestrator, not model output,
chooses commands and policies.

Repository content, issues, generated code and test output are untrusted
data. Future AI integration must restrict tool access, sandbox candidates,
redact secrets before external transmission, and make generated changes
reviewable. Prompt delimiters alone are not a security boundary.

Release workflows should use read-only default permissions, reviewed action
versions and reproducible dependencies. Package provenance and independent
security evaluation are future work.
\n## Phase 2B static metrics\n\n`catch metrics` uses the same bounded, non-executing Python source reader as\n`catch analyze`. Complexity and exception classifications are syntactic\nheuristics, not runtime safety guarantees. The metrics report has no global\nwall-clock, memory or aggregate byte limit.\n