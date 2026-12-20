import sys
from pathlib import Path

import pytest

from catch.runtime.backends._support import controlled_environment
from catch.runtime.backends.local import LocalBackend
from catch.runtime.enums import ExecutionOutcome
from catch.runtime.models import ExecutionBudget, ExecutionRequest


def test_environment_excludes_secrets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "test-secret")
    monkeypatch.setenv("OPENAI_API_KEY", "test-secret")

    environment = controlled_environment()

    assert "GITHUB_TOKEN" not in environment
    assert "OPENAI_API_KEY" not in environment


def test_environment_preserves_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PATH", "example-path")

    assert controlled_environment()["PATH"] == "example-path"


def test_local_process_cannot_inherit_secret(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CATCH_TEST_SECRET", "test-secret")

    request = ExecutionRequest(
        root=tmp_path,
        argv=(
            sys.executable,
            "-c",
            "import os; print(os.getenv('CATCH_TEST_SECRET'))",
        ),
        trusted_local=True,
    )

    result = LocalBackend().execute(request)

    assert result.outcome == ExecutionOutcome.SUCCESS
    assert result.stdout.strip() == "None"


def test_timeout_with_child_process(tmp_path: Path) -> None:
    script = (
        "import subprocess, sys, time; "
        "subprocess.Popen([sys.executable, '-c', "
        "'import time; time.sleep(30)']); "
        "time.sleep(30)"
    )

    request = ExecutionRequest(
        root=tmp_path,
        argv=(sys.executable, "-c", script),
        trusted_local=True,
        budget=ExecutionBudget(timeout_seconds=2),
    )

    result = LocalBackend().execute(request)

    assert result.outcome == ExecutionOutcome.TIMEOUT
    assert result.duration_seconds < 15
