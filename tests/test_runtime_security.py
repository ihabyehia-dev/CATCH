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


def test_windows_environment_is_case_insensitive_and_deduplicated() -> None:
    environment = controlled_environment(
        environ={
            "Path": "mixed-case",
            "PATH": "canonical",
            "SystemRoot": "C:/Windows",
            "PATHEXT": ".EXE;.CMD",
            "SECRET_TOKEN": "not-inherited",
            "github_token": "not-inherited",
        },
        case_insensitive=True,
    )

    assert environment == {
        "PATH": "canonical",
        "SYSTEMROOT": "C:/Windows",
        "PATHEXT": ".EXE;.CMD",
    }
    assert len({key.upper() for key in environment}) == len(environment)


def test_windows_environment_normalizes_single_mixed_case_inherited_key() -> None:
    environment = controlled_environment(
        environ={"Path": "only-one", "SystemRoot": "C:/Windows"},
        case_insensitive=True,
    )

    assert environment == {"PATH": "only-one", "SYSTEMROOT": "C:/Windows"}


def test_windows_environment_override_replaces_inherited_key_regardless_of_case() -> (
    None
):
    environment = controlled_environment(
        environ={"Path": "inherited", "PATHEXT": ".EXE"},
        overrides={"path": "override"},
        case_insensitive=True,
    )

    assert [key for key in environment if key.upper() == "PATH"] == ["path"]
    assert environment["path"] == "override"
    assert environment["PATHEXT"] == ".EXE"


def test_windows_environment_duplicate_override_keys_do_not_duplicate_logical_key() -> (
    None
):
    environment = controlled_environment(
        environ={},
        overrides={"PATH": "first", "path": "second"},
        case_insensitive=True,
    )

    assert len(environment) == 1
    logical = next(iter(environment.items()))
    assert logical[0].upper() == "PATH"
    assert logical[1] == "second"


def test_posix_environment_is_case_sensitive() -> None:
    environment = controlled_environment(
        environ={
            "PATH": "upper",
            "Path": "mixed",
            "path": "lower",
            "SYSTEMROOT": "root",
        },
        overrides={"PATH": "override", "path": "separate"},
        case_insensitive=False,
    )

    assert environment == {
        "PATH": "override",
        "SYSTEMROOT": "root",
        "path": "separate",
    }


def test_environment_filters_docker_variables_unless_requested() -> None:
    environ = {
        "PATH": "p",
        "DOCKER_HOST": "tcp://example.invalid:2375",
        "DOCKER_CONTEXT": "context",
    }

    local = controlled_environment(environ=environ, docker=False, case_insensitive=True)
    docker = controlled_environment(environ=environ, docker=True, case_insensitive=True)

    assert local == {"PATH": "p"}
    assert docker == {
        "PATH": "p",
        "DOCKER_HOST": "tcp://example.invalid:2375",
        "DOCKER_CONTEXT": "context",
    }


@pytest.mark.parametrize(
    "overrides",
    [
        {"": "value"},
        {"A=B": "value"},
        {"A\x00B": "value"},
        {"A": None},
        {"A": 1},
        {"A": "value\x00"},
        {1: "value"},
    ],
)
def test_environment_overrides_reject_invalid_entries(
    overrides: dict[object, object],
) -> None:
    with pytest.raises(ValueError, match="Invalid environment override"):
        controlled_environment(overrides=overrides)  # type: ignore[arg-type]


def test_local_backend_decodes_invalid_output_bytes_with_replacement(
    tmp_path: Path,
) -> None:
    script = (
        "import sys; "
        "sys.stdout.buffer.write(b'ok\\xff\\xfe'); "
        "sys.stderr.buffer.write(b'\\x80bad')"
    )
    request = ExecutionRequest(
        root=tmp_path,
        argv=(sys.executable, "-c", script),
        trusted_local=True,
    )

    result = LocalBackend().execute(request)

    assert result.outcome == ExecutionOutcome.SUCCESS
    assert result.stdout == "ok\ufffd\ufffd"
    assert result.stderr == "\ufffdbad"


def test_local_backend_sets_utf8_io_and_preserves_path(tmp_path: Path) -> None:
    request = ExecutionRequest(
        root=tmp_path,
        argv=(
            sys.executable,
            "-c",
            "import os; print(os.environ.get('PYTHONIOENCODING')); "
            "print(bool(os.environ.get('PATH') or os.environ.get('Path')))",
        ),
        trusted_local=True,
    )

    result = LocalBackend().execute(request)

    assert result.outcome == ExecutionOutcome.SUCCESS
    assert result.stdout.splitlines() == ["utf-8", "True"]
