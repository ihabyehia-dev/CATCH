# Phase 3D — CATCH Scope (baseline line coverage)

Scope executes pytest with `coverage.py` inside an existing CATCH runtime backend and emits a versioned, bounded JSON envelope. It collects per-test outcomes, executable and missing statement lines, per-file and aggregate line percentages. Percentages are `null` when no executable lines exist or when the report is incomplete. A failing test suite may still yield a complete coverage report; check `execution.outcome` separately.

## Setup

Install `pip install -e ".[runtime,dev]"` for trusted local execution. For Docker, build `docker build --pull=false -f docker/pytest.Dockerfile -t catch-pytest:3.12 .` (the build stage requires access to pinned package artifacts). Then use `DockerBackend(image="catch-pytest:3.12")`. Docker runs as UID 65532 with networking disabled, read-only root filesystem and workspace, and bounded CPU, memory, process count and execution time. The workspace is snapshotted; no runtime dependency installation occurs.

```python
from pathlib import Path
from catch.runtime.backends.docker import DockerBackend
from catch.scope import run_coverage

result = run_coverage(
    DockerBackend(image="catch-pytest:3.12"), Path("."), source="src", args=("-q",)
)
print(result.to_dict())
```

Use `LocalBackend()` only with `trusted_local=True`; local execution is **not** sandboxed.

## Scope and limitations

This is statement/line coverage, not branch, path, subprocess, or cross-language coverage. `source` is a workspace-relative path, package or directory, and the project must have pytest and coverage.py installed in the chosen environment. The baseline collects instrumented files visible to coverage.py; unexecuted files may be omitted if the source argument cannot be resolved as importable or discoverable code. A report may be incomplete after timeout, infrastructure failure, truncation, missing dependencies, or invalid JSON. Tests and imports can have side effects under trusted local execution. The coverage report is process-generated data, not a cryptographic attestation; do not treat untrusted test output as authenticated evidence. `coverage.py` in-memory collection avoids `.coverage` files, and pytest cache is disabled, but user test code may attempt its own filesystem writes. The Docker snapshot is read-only during execution.
