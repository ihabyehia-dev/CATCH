# Restricted Docker pytest integration

CATCH's pytest adapter runs through the existing runtime backend. The Docker
backend retains its non-root execution, disabled network, read-only workspace,
resource limits, and cleanup policy.

## Build an explicitly allowlisted image

Run from the repository root on a Linux Docker engine:

```powershell
docker image inspect python:3.12-slim
docker build --pull=false -f docker/pytest.Dockerfile -t catch-pytest:3.12 .
```

The Dockerfile installs pytest 9.2.0 **at build time**, which may require
network access. Test execution uses `--pull=never` and `--network=none`.
The image tag is allowlisted, but not pinned by digest; review the base image
and build process before using it with untrusted code.

## Execute

```python
from pathlib import Path
from catch.runtime.backends.docker import DockerBackend
from catch.testing.pytest_adapter import run_pytest

result = run_pytest(
    DockerBackend(image="catch-pytest:3.12"),
    Path("."),
    args=("-q", "-p", "no:cacheprovider"),
)
print(result.to_dict())
```

The image must already be present locally. The cache provider is disabled
because the project workspace is read-only. The Docker backend does not need
`trusted_local=True`.

## Verification

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_pytest_docker_integration.py -v
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe -m mypy src
```

The Docker integration tests skip when the dedicated image is unavailable;
**skips do not count as Docker validation**.

## Limits

This image includes pytest, not arbitrary project dependencies. Additional
dependencies require separately reviewed and explicitly allowlisted images.
Do not allow arbitrary image names or install packages during execution.
Docker isolation reduces risk but does not guarantee containment of malicious
code. Excessive terminal output may truncate the structured report.
