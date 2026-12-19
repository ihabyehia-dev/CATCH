# Phase 2C-B: opt-in repository-wide budgets

The existing `catch analyze . --format json` and `--format envelope` retain
schema version 1. The new `--format budget` produces an additive JSON wrapper
with `budget_schema_version`, `complete`, `exceeded`, `usage`, and
`analysis` (the unchanged v1 analysis object).

```toml
[tool.catch]
max_discovered_files = 10000
max_analyzed_files = 5000
max_total_bytes = 52428800
max_file_bytes = 2097152
max_ast_nodes = 2000000
max_duration_seconds = 30
```

```sh
catch analyze . --format budget --max-total-bytes 10485760
```

```python
from catch.config import load_config
from catch.lens.budgets import analyze_repository_bounded

result = analyze_repository_bounded(".", load_config("."))
print(result.complete, result.exceeded, result.usage.to_dict())
```

Limits are repository-wide for the opt-in budget report. The byte budget
limits aggregate source bytes read, not the bytes used by filesystem metadata
or configuration. The AST-node ceiling is enforced after AST construction,
before fact extraction; it is **not** a memory cap. The elapsed-time ceiling
uses a monotonic clock and is **best effort**, not a hard timeout.
The existing discovery-entry cap remains in effect. This is not a sandbox
against concurrent filesystem mutation or maliciously constructed source.

Budget exhaustion returns exit code 4 and an explicit incomplete report.
Invalid configuration returns exit code 2. The default analysis format
remains unchanged for compatibility.
