import subprocess
from pathlib import Path

import pytest

from catch.runtime.backends.docker import DockerBackend
from catch.runtime.enums import ExecutionOutcome
from catch.runtime.models import ExecutionBudget, ExecutionRequest


@pytest.fixture
def backend() -> DockerBackend:
    instance = DockerBackend()

    if not instance.is_available():
        pytest.skip("Docker engine unavailable")

    engine = subprocess.run(
        ["docker", "info", "--format", "{{.OSType}}"],
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )
    if engine.stdout.strip() != "linux":
        pytest.skip("Linux containers required")

    return instance


def test_docker_image_policy() -> None:
    with pytest.raises(ValueError):
        DockerBackend(image="unknown-image")


def test_docker_execution(
    backend: DockerBackend,
    tmp_path: Path,
) -> None:
    request = ExecutionRequest(
        root=tmp_path,
        argv=("python", "-c", "print('hello')"),
    )

    result = backend.execute(request)

    assert result.outcome == ExecutionOutcome.SUCCESS
    assert result.stdout.strip() == "hello"
    assert result.backend == "docker"


def test_docker_non_root(
    backend: DockerBackend,
    tmp_path: Path,
) -> None:
    request = ExecutionRequest(
        root=tmp_path,
        argv=("python", "-c", "import os; print(os.getuid())"),
    )

    result = backend.execute(request)

    assert result.outcome == ExecutionOutcome.SUCCESS
    assert result.stdout.strip() == "65532"


def test_docker_read_only_workspace(
    backend: DockerBackend,
    tmp_path: Path,
) -> None:
    request = ExecutionRequest(
        root=tmp_path,
        argv=("python", "-c", "open('/workspace/test.txt', 'w')"),
    )

    result = backend.execute(request)

    assert result.outcome == ExecutionOutcome.FAILED
    assert not (tmp_path / "test.txt").exists()


def test_docker_timeout(
    backend: DockerBackend,
    tmp_path: Path,
) -> None:
    request = ExecutionRequest(
        root=tmp_path,
        argv=("python", "-c", "import time; time.sleep(30)"),
        budget=ExecutionBudget(timeout_seconds=5),
    )

    result = backend.execute(request)

    assert result.outcome == ExecutionOutcome.TIMEOUT


def test_docker_network_isolation(
    backend: DockerBackend,
    tmp_path: Path,
) -> None:
    request = ExecutionRequest(
        root=tmp_path,
        argv=(
            "python",
            "-c",
            "import socket; print(sorted(socket.if_nameindex()))",
        ),
    )

    result = backend.execute(request)

    assert result.outcome == ExecutionOutcome.SUCCESS
    assert result.stdout.strip() == "[(1, 'lo')]"
