import os

from catch.runtime.backends._support import controlled_environment


def test_windows_local_environment_preserves_username() -> None:
    env = controlled_environment(
        environ={
            "USERNAME": "catch-test-user",
            "PATH": "test-path",
            "SECRET_TOKEN": "private",
        },
        case_insensitive=True,
    )
    if os.name == "nt":
        assert env["USERNAME"] == "catch-test-user"
    else:
        assert "USERNAME" not in env
    assert env["PATH"] == "test-path"
    assert "SECRET_TOKEN" not in env


def test_docker_environment_does_not_inherit_username() -> None:
    env = controlled_environment(
        environ={"USERNAME": "catch-test-user", "PATH": "test-path"},
        docker=True,
        case_insensitive=True,
    )
    assert "USERNAME" not in env
