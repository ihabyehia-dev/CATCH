"""Differential and adversarial tests for the literal-only executor."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from catch.selection.pure import run_pure_selection


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def _project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    (root / "src").mkdir(parents=True)
    (root / "tests").mkdir()
    for name in ("alpha", "beta"):
        (root / "src" / f"{name}.py").write_text(
            f"def value():\n    return '{name}'\n", newline="\n"
        )
        (root / "tests" / f"test_{name}.py").write_text(
            f"from {name} import value\n\ndef test_{name}():\n    assert value() == '{name}'\n",
            newline="\n",
        )
    _git(root, "init")
    # Pin Git line-ending semantics across Windows and POSIX.
    _git(root, "config", "core.autocrlf", "false")
    _git(root, "config", "core.safecrlf", "false")
    _git(root, "-c", "user.email=test@example.org", "-c", "user.name=Test", "add", ".")
    _git(
        root,
        "-c",
        "user.email=test@example.org",
        "-c",
        "user.name=Test",
        "commit",
        "-m",
        "baseline",
    )
    (root / "src" / "alpha.py").write_text(
        "def value():\n    return 'changed'\n", newline="\n"
    )
    return root


def test_optimized_excludes_independent_and_matches_full(tmp_path: Path) -> None:
    root = _project(tmp_path)
    optimized = run_pure_selection(root)
    full = run_pure_selection(root, optimized=False)
    assert optimized.status == "optimized"
    assert len(optimized.selected) == 1
    assert len(optimized.excluded) == 1
    assert len(full.selected) == 2
    assert optimized.failed == ("tests/test_alpha.py::test_alpha",)
    assert full.failed == optimized.failed
    assert set(optimized.passed).issubset(full.passed)


@pytest.mark.parametrize(
    "change",
    [
        "fixture",
        "config",
        "dynamic",
        "global",
        "monkeypatch",
        "test_change",
        "new_source",
        "symlink",
    ],
)
def test_unsafe_changes_fail_closed(tmp_path: Path, change: str) -> None:
    root = _project(tmp_path)
    if change == "fixture":
        (root / "tests" / "conftest.py").write_text("import pytest\n", newline="\n")
    elif change == "config":
        (root / "pytest.ini").write_text("[pytest]\n", newline="\n")
    elif change == "dynamic":
        (root / "src" / "alpha.py").write_text(
            "def value():\n    return __import__('os')\n", newline="\n"
        )
    elif change == "global":
        (root / "src" / "alpha.py").write_text(
            "state = []\ndef value():\n    return state\n", newline="\n"
        )
    elif change == "monkeypatch":
        (root / "tests" / "test_alpha.py").write_text("import pytest\n", newline="\n")
    elif change == "test_change":
        (root / "tests" / "test_alpha.py").write_text(
            "from alpha import value\n\ndef test_alpha():\n    assert value() == 'wrong'\n",
            newline="\n",
        )
    elif change == "new_source":
        (root / "src" / "extra.py").write_text(
            "def extra():\n    return 1\n", newline="\n"
        )
    else:
        try:
            (root / "tests" / "link.py").symlink_to(root / "src" / "alpha.py")
        except (OSError, NotImplementedError):
            pytest.skip("Symlinks unavailable")
    assert run_pure_selection(root).status == "fallback"


def test_unchanged_sources_are_not_optimized(tmp_path: Path) -> None:
    root = _project(tmp_path)
    (root / "src" / "alpha.py").write_text(
        "def value():\n    return 'alpha'\n", newline="\n"
    )
    assert run_pure_selection(root).status == "fallback"
