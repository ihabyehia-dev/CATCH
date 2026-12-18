"""Verify the installed CLI and module entry point."""

import subprocess
import sys
import sysconfig
from pathlib import Path

import pytest

from catch import __version__


@pytest.mark.parametrize("args", [[], ["--help"]])
def test_help(args: list[str]) -> None:
    result = subprocess.run(
        [sys.executable, "-I", "-m", "catch", *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0
    assert "usage: catch" in result.stdout
    assert result.stderr == ""


def test_version() -> None:
    result = subprocess.run(
        [sys.executable, "-I", "-m", "catch", "--version"],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0
    assert result.stdout.strip() == f"catch {__version__}"


def test_unknown_argument() -> None:
    result = subprocess.run(
        [sys.executable, "-I", "-m", "catch", "--unknown"],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 2
    assert result.stderr


def test_installed_console_script() -> None:
    executable = Path(sysconfig.get_path("scripts")) / (
        "catch.exe" if sys.platform == "win32" else "catch"
    )
    assert executable.is_file()
    result = subprocess.run(
        [str(executable), "--version"],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0
    assert result.stdout.strip() == f"catch {__version__}"
