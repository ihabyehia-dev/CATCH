"""Real pytest adversarial differential checks for the restricted selection prototype.

These are integration tests: both modes spawn independent pytest processes.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from catch.selection.pytest_pure import run_pure_pytest


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def _project(root: Path, *, modules: int, changed: int, failing: bool) -> Path:
    (root / "src").mkdir(parents=True)
    (root / "tests").mkdir()
    for index in range(modules):
        (root / "src" / f"module{index}.py").write_text(
            f"def value():\n    return {index}\n", encoding="utf-8", newline="\n"
        )
        (root / "tests" / f"test_module{index}.py").write_text(
            f"from module{index} import value\n\ndef test_value():\n    assert value() == {index}\n",
            encoding="utf-8",
            newline="\n",
        )
    _git(root, "init")
    _git(root, "config", "core.autocrlf", "false")
    _git(root, "add", ".")
    _git(
        root,
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.org",
        "commit",
        "-m",
        "baseline",
    )
    for index in range(changed):
        value = index + 100 if failing and index == 0 else index
        (root / "src" / f"module{index}.py").write_text(
            f"def value():\n    return {value}\n\n", encoding="utf-8", newline="\n"
        )
    return root


@pytest.mark.parametrize(
    ("modules", "changed", "failing"),
    [
        (2, 1, False),
        (2, 1, True),
        (4, 1, False),
        (4, 1, True),
        (4, 2, False),
        (4, 2, True),
        (8, 1, False),
        (8, 1, True),
        (8, 4, False),
        (8, 4, True),
    ],
)
def test_real_pytest_matches_full_when_unaffected_tests_pass(
    tmp_path: Path,
    modules: int,
    changed: int,
    failing: bool,
) -> None:
    root = _project(
        tmp_path / "project", modules=modules, changed=changed, failing=failing
    )
    optimized = run_pure_pytest(root)
    full = run_pure_pytest(root, optimized=False)
    assert optimized.status == "optimized", optimized.reasons
    assert full.status == "full", full.reasons
    assert optimized.returncode == full.returncode == (1 if failing else 0)
    assert len(optimized.selected) == changed
    assert len(optimized.excluded) == modules - changed
    assert len(full.selected) == modules
    assert not full.excluded
    assert ("1 failed" in optimized.stdout) == failing
    assert ("1 failed" in full.stdout) == failing


def test_existing_unrelated_failure_is_not_detected_by_prototype(
    tmp_path: Path,
) -> None:
    """Document the key blocker: selection has no proof of a green baseline."""
    root = _project(tmp_path / "project", modules=2, changed=1, failing=False)
    (root / "tests" / "test_module1.py").write_text(
        "from module1 import value\n\ndef test_value():\n    assert value() == 999\n",
        encoding="utf-8",
        newline="\n",
    )
    # A changed test file must trigger fallback; the contract catches this.
    assert run_pure_pytest(root).status == "fallback"


def test_preexisting_baseline_failure_fails_closed(tmp_path: Path) -> None:
    """A committed failing test cannot be silently excluded."""
    root = tmp_path / "project"
    (root / "src").mkdir(parents=True)
    (root / "tests").mkdir()
    for index in range(2):
        (root / "src" / f"module{index}.py").write_text(
            f"def value():\n    return {index}\n", encoding="utf-8", newline="\n"
        )
        expected = 999 if index == 1 else index
        (root / "tests" / f"test_module{index}.py").write_text(
            f"from module{index} import value\n\ndef test_value():\n    assert value() == {expected}\n",
            encoding="utf-8",
            newline="\n",
        )
    _git(root, "init")
    _git(root, "config", "core.autocrlf", "false")
    _git(root, "add", ".")
    _git(
        root,
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.org",
        "commit",
        "-m",
        "baseline",
    )
    (root / "src" / "module0.py").write_text(
        "def value():\n    return 0\n\n", encoding="utf-8", newline="\n"
    )
    optimized = run_pure_pytest(root)
    full = run_pure_pytest(root, optimized=False)
    assert optimized.status == "fallback"
    assert optimized.returncode is None
    assert "Excluded tests fail" in optimized.reasons[0]
    assert full.returncode == 1
