"""Docker pytest integration; requires the dedicated local image."""

import shutil
import subprocess
from pathlib import Path

import pytest

from catch.runtime.backends.docker import DockerBackend
from catch.runtime.enums import ExecutionOutcome
from catch.testing.pytest_adapter import run_pytest


@pytest.fixture
def docker_pytest() -> DockerBackend:
    if shutil.which("docker") is None:
        pytest.skip("Docker executable unavailable")
    try:
        engine = subprocess.run(
            ["docker", "info", "--format", "{{.OSType}}"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        image = subprocess.run(
            ["docker", "image", "inspect", "catch-pytest:3.12"],
            capture_output=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        pytest.skip("Docker engine unavailable")
    if engine.returncode != 0 or engine.stdout.strip() != "linux":
        pytest.skip("Linux Docker engine required")
    if image.returncode != 0:
        pytest.skip("Build catch-pytest:3.12 to run this test")
    return DockerBackend(image="catch-pytest:3.12")


def test_pytest_docker_collects_outcomes(
    docker_pytest: DockerBackend, tmp_path: Path
) -> None:
    (tmp_path / "test_sample.py").write_text(
        "import pytest\n"
        "def test_ok(): assert True\n"
        "def test_bad(): assert False\n"
        "@pytest.mark.skip(reason='later')\n"
        "def test_skip(): pass\n"
        "@pytest.fixture\n"
        "def broken(): raise RuntimeError('setup broken')\n"
        "def test_error(broken): pass\n",
        encoding="utf-8",
    )
    result = run_pytest(docker_pytest, tmp_path, args=("-q", "-p", "no:cacheprovider"))
    assert result.report_complete, (result.error, result.execution.stderr)
    assert result.counts == {
        "passed": 1,
        "failed": 1,
        "skipped": 1,
        "error": 1,
        "xfail": 0,
        "xpass": 0,
    }
    assert result.execution.outcome == ExecutionOutcome.FAILED
    assert result.execution.backend == "docker"


def test_pytest_docker_does_not_modify_source(
    docker_pytest: DockerBackend, tmp_path: Path
) -> None:
    source = tmp_path / "test_sample.py"
    source.write_text("def test_ok(): assert True\n", encoding="utf-8")
    result = run_pytest(docker_pytest, tmp_path, args=("-q", "-p", "no:cacheprovider"))
    assert result.report_complete, (result.error, result.execution.stderr)
    assert result.counts["passed"] == 1
    assert result.execution.outcome == ExecutionOutcome.SUCCESS
    assert source.read_text(encoding="utf-8") == "def test_ok(): assert True\n"
