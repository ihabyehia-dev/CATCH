"""Adversarial regressions: historical coverage cannot authorize skipping tests."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from catch.selection.advanced import intelligent_select
from catch.selection.evidence import fingerprint, write_evidence


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "core.autocrlf", "false")
    _git(tmp_path, "config", "user.email", "test@example.com")
    _git(tmp_path, "config", "user.name", "Test")
    (tmp_path / "src").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "src" / "alpha.py").write_text("def value():\n    return 1\n")
    (tmp_path / "src" / "beta.py").write_text("def value():\n    return 2\n")
    (tmp_path / "tests" / "test_alpha.py").write_text(
        "def test_alpha():\n    assert True\n"
    )
    (tmp_path / "tests" / "test_beta.py").write_text(
        "def test_beta():\n    assert True\n"
    )
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "baseline")
    return tmp_path


def _evidence(root: Path) -> Path:
    target = root.parent / "evidence.json"
    write_evidence(
        target,
        {
            "schema_version": 1,
            "complete": True,
            "fingerprint": fingerprint(root),
            "stable_fingerprint": fingerprint(root, stable_only=True),
            "tests": {
                "tests/test_alpha.py::test_alpha": {
                    "files": ["src/alpha.py"],
                    "duration_seconds": 0.1,
                },
                "tests/test_beta.py::test_beta": {
                    "files": ["src/beta.py"],
                    "duration_seconds": 0.1,
                },
            },
        },
    )
    return target


@pytest.mark.parametrize(
    "new_source",
    [
        "def value():\n    from beta import value as other\n    return other()\n",
        "def value():\n    return __import__('beta').value()\n",
        "def value():\n    return globals().get('value', lambda: 2)()\n",
    ],
)
def test_optimized_never_excludes_on_new_dependencies(
    repo: Path, new_source: str
) -> None:
    evidence = _evidence(repo)
    (repo / "src" / "alpha.py").write_text(new_source)
    decision = intelligent_select(repo, mode="optimized", evidence_path=evidence)
    assert decision.evidence_status != "valid"
    assert not decision.excluded_nodes
    assert not decision.selected_nodes
    assert decision.selection.fallback


def test_conservative_remains_full_suite(repo: Path) -> None:
    evidence = _evidence(repo)
    (repo / "src" / "alpha.py").write_text("def value():\n    return 3\n")
    decision = intelligent_select(repo, mode="conservative", evidence_path=evidence)
    assert not decision.excluded_nodes
    assert decision.selection.fallback
