from pathlib import Path

import pytest

from catch.runtime.backends.docker import DockerBackend
from catch.scope.coverage import run_coverage


@pytest.fixture
def docker_scope() -> DockerBackend:
    backend = DockerBackend(image="catch-pytest:3.12")
    if not backend.is_available():
        pytest.skip("Docker engine unavailable")
    import subprocess

    result = subprocess.run(
        ["docker", "image", "inspect", "catch-pytest:3.12"],
        capture_output=True,
        timeout=10,
        check=False,
    )
    if result.returncode != 0:
        pytest.skip("Build the catch-pytest:3.12 image first")
    return backend


def test_scope_docker(docker_scope: DockerBackend, tmp_path: Path) -> None:
    app = tmp_path / "app.py"
    app.write_text("def f(x):\n    return x + 1\n")
    (tmp_path / "test_app.py").write_text(
        "from app import f\ndef test_f(): assert f(2) == 3\n"
    )
    result = run_coverage(docker_scope, tmp_path, source="app.py", args=("-q",))
    assert result.report_complete, (result.error, result.execution.stderr)
    assert result.percent == 100
    assert app.read_text() == "def f(x):\n    return x + 1\n"
    assert not (tmp_path / ".coverage").exists()
