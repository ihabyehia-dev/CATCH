"""End-to-end CLI tests (installed package, isolated interpreter)."""

from __future__ import annotations

import json
import subprocess
import sys
import sysconfig
from pathlib import Path

import pytest

from catch import __version__
from conftest import write


def run_cli(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", "-m", "catch", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=cwd,
        check=False,
        timeout=30,
    )


def test_help_exits_zero():
    result = run_cli("--help")
    assert result.returncode == 0
    assert "usage: catch" in result.stdout
    assert "analyze" in result.stdout
    assert result.stderr == ""


def test_version():
    result = run_cli("--version")
    assert result.returncode == 0
    assert result.stdout.strip() == f"catch {__version__}"


def test_no_arguments_is_a_usage_error():
    result = run_cli()
    assert result.returncode == 2
    assert "usage: catch" in result.stderr
    assert "Traceback" not in result.stderr


def test_unknown_command_is_a_usage_error():
    result = run_cli("inspect", ".")
    assert result.returncode == 2
    assert result.stderr


def test_analyze_text_output(tmp_path):
    write(tmp_path, "app.py", "def main():\n    return 0\n")
    result = run_cli("analyze", str(tmp_path))
    assert result.returncode == 0
    assert result.stdout.startswith("CATCH repository analysis")
    assert "files: 1 (source: 1, test: 0)" in result.stdout
    assert "functions: 1" in result.stdout
    assert result.stderr == ""


def test_analyze_json_output(tmp_path):
    write(tmp_path, "pkg/mod.py", "import os\n")
    result = run_cli("analyze", str(tmp_path), "--format", "json")
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["schema_version"] == 1
    assert payload["root"] == "."
    assert payload["files"][0]["path"] == "pkg/mod.py"
    assert payload["files"][0]["imports"][0]["module"] == "os"
    assert payload["statistics"]["imports_total"] == 1
    assert result.stderr == ""


def test_json_output_is_a_single_clean_document(tmp_path):
    write(tmp_path, "app.py", "x = 1\n")
    result = run_cli("analyze", str(tmp_path), "--format", "json")
    assert result.stdout.lstrip().startswith("{")
    assert result.stdout.rstrip().endswith("}")
    json.loads(result.stdout)


def test_bad_path_exit_code_and_message(tmp_path):
    result = run_cli("analyze", str(tmp_path / "nonexistent"))
    assert result.returncode == 3
    assert "does not exist" in result.stderr
    assert "Traceback" not in result.stderr
    assert result.stdout == ""


def test_file_instead_of_directory_exit_code(tmp_path):
    result = run_cli("analyze", str(write(tmp_path, "file.py", "x = 1\n")))
    assert result.returncode == 3
    assert "not a directory" in result.stderr


def test_diagnostics_exit_code(tmp_path):
    write(tmp_path, "broken.py", "def broken(:\n")
    result = run_cli("analyze", str(tmp_path))
    assert result.returncode == 4
    assert "[syntax-error]" in result.stdout


def test_console_script_is_installed():
    executable = Path(sysconfig.get_path("scripts")) / (
        "catch.exe" if sys.platform == "win32" else "catch"
    )
    assert executable.is_file(), "install the package before running tests"
    result = subprocess.run(
        [str(executable), "--version"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=30,
    )
    assert result.returncode == 0
    assert result.stdout.strip() == f"catch {__version__}"


def test_analyze_relative_path_from_working_directory(tmp_path):
    write(tmp_path, "app.py", "x = 1\n")
    result = run_cli("analyze", ".", cwd=tmp_path)
    assert result.returncode == 0
    assert "path: ." in result.stdout
    assert "files: 1" in result.stdout


@pytest.mark.skipif(
    sys.platform == "win32", reason="Windows disallows control characters in filenames"
)
def test_terminal_control_characters_are_escaped(tmp_path):
    write(tmp_path, "evil\x1b[2J.py", "def broken(:\n")
    result = run_cli("analyze", str(tmp_path))
    assert result.returncode == 4
    assert "\x1b" not in result.stdout
    assert "\\x1b" in result.stdout


def test_isolated_module_invocation_does_not_import_checkout(tmp_path):
    write(tmp_path, "catch.py", "raise SystemExit('not the installed package')\n")
    result = run_cli("analyze", ".", cwd=tmp_path)
    assert result.returncode == 0
    assert "files: 1" in result.stdout


def test_diagnostic_json_exit_code(tmp_path):
    write(tmp_path, "broken.py", "def broken(:\n")
    result = run_cli("analyze", str(tmp_path), "--format", "json")
    assert result.returncode == 4
    payload = json.loads(result.stdout)
    assert payload["statistics"]["diagnostics_total"] == 1
    assert payload["files"][0]["diagnostics"][0]["category"] == "syntax-error"
    assert result.stderr == ""


def test_analyze_help():
    result = run_cli("analyze", "--help")
    assert result.returncode == 0
    assert "--format" in result.stdout
