# Pytest integration (Phase 3C)

`catch.testing.run_pytest` is a framework adapter layered on top of the existing
`ExecutionBackend` protocol. It does not change runtime contracts or enable
execution without an explicit trust decision.

```python
from pathlib import Path
from catch.runtime.backends.local import LocalBackend
from catch.testing import run_pytest

result = run_pytest(LocalBackend(), Path("."), trusted_local=True)
print(result.to_dict())
```

The adapter launches pytest in a child interpreter, registers a pytest hook
plugin, and returns versioned JSON with individual test outcomes (`passed`,
`failed`, `skipped`, `error`), durations, and bounded failure messages. Collection
errors are represented as `error` records. The underlying `ExecutionResult` is
preserved. An incomplete or truncated report is **not** interpreted as a
successful test run; check `report_complete` before trusting `counts`.

Local execution is **not sandboxed**. Only run trusted repositories with
`trusted_local=True`. Docker retains its restricted workspace and execution
policy, but the current allowlisted `python:3.12-slim` image does not include
pytest by default; use a supported pre-provisioned environment before expecting
pytest integration to work in Docker. No network installation is attempted.

Phase 3C does not implement coverage analysis, a CLI `catch test` command,
change-impact selection, or support for non-pytest frameworks. Those remain
separate milestones.
