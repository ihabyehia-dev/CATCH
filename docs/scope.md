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

## Source selection

When `source` is omitted (`None`), Scope automatically selects production code instead of instrumenting the whole workspace:

- `src/` is preferred when it contains non-test Python source, together with any top-level production `.py` modules.
- Otherwise root-level package directories (those with a regular `__init__.py` marker or identifier-named package children) are selected; if no package markers are present, root-level source directories containing production Python are selected.
- Top-level production `.py` modules are included, while `test_*.py`, `*_test.py`, `test.py`, `conftest.py`, `setup.py`, `noxfile.py`, test directories, caches, virtual environments, docs/scripts/examples and other common non-production directories are excluded from auto-detection.
- Symlinks and Windows reparse points/junctions are skipped during auto-detection.
- The resolved selection is reported in `CoverageResult.sources` and in the `sources` field of JSON results, pipeline coverage, Verify coverage stage data and coverage summaries/HTML.

Passing an explicit `source` (for example `--source src`, `--source calc.py` or `--source .`) disables auto-detection and is honored unchanged. Explicit `"."` can include test files, as requested. If no production source is found, a complete report has empty `files`, empty `sources` and a `null` percentage rather than fabricated coverage.

## Scope and limitations

This is statement/line coverage, not branch, path, subprocess, or cross-language coverage. `source` is a workspace-relative path, package or directory, and the project must have pytest and coverage.py installed in the chosen environment. Automatic source detection is a best-effort layout heuristic, not a complete dependency or packaging model; pass `source` explicitly for nonstandard layouts. The baseline collects instrumented files visible to coverage.py; unexecuted files may be omitted if the source argument cannot be resolved as importable or discoverable code. A report may be incomplete after timeout, infrastructure failure, truncation, missing dependencies, or invalid JSON. Tests and imports can have side effects under trusted local execution. The coverage report is process-generated data, not a cryptographic attestation; do not treat untrusted test output as authenticated evidence. `coverage.py` in-memory collection avoids `.coverage` files, and pytest cache is disabled, but user test code may attempt its own filesystem writes. The Docker snapshot is read-only during execution.
