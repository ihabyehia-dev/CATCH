"""Real Docker integration; requires the prebuilt allowlisted pytest image."""

import subprocess
from pathlib import Path

import pytest

from catch.pipeline import run_pipeline
from catch.runtime.backends.docker import DockerBackend


def test_pipeline_docker(tmp_path: Path) -> None:
    backend = DockerBackend(image="catch-pytest:3.12")
    if not backend.is_available():
        pytest.skip("Docker unavailable")
    image = subprocess.run(
        ["docker", "image", "inspect", "catch-pytest:3.12"],
        capture_output=True,
        check=False,
        timeout=15,
    )
    if image.returncode:
        pytest.skip("Build catch-pytest:3.12 first")
    (tmp_path / "app.py").write_text("def f():\n    return 42\n")
    (tmp_path / "test_app.py").write_text(
        "from app import f\ndef test_f():\n    assert f() == 42\n"
    )
    result = run_pipeline(backend, tmp_path, source="app.py", args=("-q",))
    assert result.complete, result.to_dict()["errors"]
    assert result.tests_passed is True
