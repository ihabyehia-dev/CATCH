"""Real pytest differential tests for the restricted pure domain."""

from __future__ import annotations

from pathlib import Path

import pytest

from catch.selection.pytest_pure import run_pure_pytest
from test_selection_pure import _project


def test_real_pytest_differential_failure(tmp_path: Path) -> None:
    root = _project(tmp_path)
    optimized = run_pure_pytest(root)
    full = run_pure_pytest(root, optimized=False)
    assert optimized.status == "optimized"
    assert optimized.returncode == full.returncode == 1
    assert len(optimized.selected) == 1
    assert len(optimized.excluded) == 1
    assert len(full.selected) == 2
    assert "1 failed" in optimized.stdout
    assert "1 failed" in full.stdout


def test_real_pytest_differential_success(tmp_path: Path) -> None:
    root = _project(tmp_path)
    (root / "src" / "alpha.py").write_text(
        "def value():\n    return 'alpha'\n", newline="\n"
    )
    (root / "src" / "beta.py").write_text(
        "def value():\n    return 'new'\n", newline="\n"
    )
    (root / "tests" / "test_beta.py").write_text(
        "from beta import value\n\ndef test_beta():\n    assert value() == 'new'\n",
        newline="\n",
    )
    # Test changes are ineligible: this is a critical fail-closed case.
    assert run_pure_pytest(root).status == "fallback"


@pytest.mark.parametrize("unsafe", ["conftest", "pytest_ini", "plugin", "extra"])
def test_real_pytest_rejects_unsafe(tmp_path: Path, unsafe: str) -> None:
    root = _project(tmp_path)
    if unsafe == "conftest":
        (root / "tests" / "conftest.py").write_text(
            "def pytest_runtest_setup(item): pass\n"
        )
    elif unsafe == "pytest_ini":
        (root / "pytest.ini").write_text("[pytest]\n")
    elif unsafe == "plugin":
        (root / "tests" / "test_alpha.py").write_text("import pytest\n")
    else:
        (root / "setup.py").write_text("print('side effect')\n")
    result = run_pure_pytest(root)
    assert result.status == "fallback"
    assert result.returncode is None


def test_real_pytest_requires_valid_timeout(tmp_path: Path) -> None:
    assert run_pure_pytest(_project(tmp_path), timeout=0).status == "fallback"


def test_real_pytest_subprocess_uses_explicit_utf8_replacement(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = _project(tmp_path)
    captured: dict[str, object] = {}

    class Completed:
        returncode = 0
        stdout = "1 passed \ufffd"
        stderr = "warning \ufffd"

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured["kwargs"] = kwargs
        return Completed()

    import catch.selection.pytest_pure as pytest_pure

    class SubprocessShim:
        @staticmethod
        def run(command, **kwargs):
            return fake_run(command, **kwargs)

    monkeypatch.setattr(pytest_pure, "subprocess", SubprocessShim)

    result = run_pure_pytest(root)

    assert result.status == "optimized"
    assert result.returncode == 0
    assert result.stdout.endswith("\ufffd")
    assert result.stderr.endswith("\ufffd")
    kwargs = captured["kwargs"]
    assert isinstance(kwargs, dict)
    assert kwargs["encoding"] == "utf-8"
    assert kwargs["errors"] == "replace"
    assert kwargs["text"] is True
    env = kwargs["env"]
    assert isinstance(env, dict)
    assert env["PYTHONIOENCODING"] == "utf-8"
    assert env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] == "1"
    assert env["PYTHONDONTWRITEBYTECODE"] == "1"
