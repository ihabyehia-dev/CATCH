"""Phase 4 fail-closed change detection regression tests."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from catch.selection import detect_changes, select_tests


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.email", "test@example.com")
    git(tmp_path, "config", "user.name", "Test")
    # Avoid platform-dependent autocrlf rewriting fixture files on Windows.
    git(tmp_path, "config", "core.autocrlf", "false")
    (tmp_path / "module.py").write_text("value = 1\n")
    (tmp_path / "test_module.py").write_text(
        "from module import value\n\ndef test_value():\n    assert value == 1\n"
    )
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "initial")
    return tmp_path


def test_modified_file(repo: Path) -> None:
    (repo / "module.py").write_text("value = 2\n")
    changes = detect_changes(repo)
    assert [(c.path, c.status) for c in changes] == [("module.py", "M")]


def test_untracked_unicode(repo: Path) -> None:
    (repo / "sp ace-é.py").write_text("x = 1\n")
    assert any(c.path == "sp ace-é.py" for c in detect_changes(repo))


def test_revision_diff(repo: Path) -> None:
    (repo / "module.py").write_text("value = 2\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "second")
    assert any(c.path == "module.py" for c in detect_changes(repo, base="HEAD~1"))


def test_rename(repo: Path) -> None:
    git(repo, "mv", "module.py", "renamed.py")
    assert any(
        c.old_path == "module.py" and c.path == "renamed.py"
        for c in detect_changes(repo)
    )


def test_selection_fails_closed(repo: Path) -> None:
    (repo / "module.py").write_text("value = 2\n")
    result = select_tests(repo, mode="optimized")
    assert result.fallback
    assert not result.excluded_tests
    assert "test_module.py" in result.selected_tests
    assert result.to_dict()["schema_version"] == 1


def test_invalid_revision(repo: Path) -> None:
    with pytest.raises(ValueError, match="Invalid base revision"):
        detect_changes(repo, base="--evil")


def test_not_git_repo(tmp_path: Path) -> None:
    result = select_tests(tmp_path)
    assert result.fallback
    assert result.error


def test_base_includes_dirty_worktree(repo: Path) -> None:
    (repo / "module.py").write_text("value = 99\n")
    assert ("module.py", "M") in [
        (c.path, c.status) for c in detect_changes(repo, base="HEAD")
    ]


def test_base_includes_untracked_file(repo: Path) -> None:
    (repo / "new_dependency.py").write_text("enabled = True\n")
    assert ("new_dependency.py", "A") in [
        (c.path, c.status) for c in detect_changes(repo, base="HEAD")
    ]


def test_base_includes_staged_change(repo: Path) -> None:
    (repo / "module.py").write_text("value = 3\n")
    git(repo, "add", "module.py")
    assert ("module.py", "M") in [
        (c.path, c.status) for c in detect_changes(repo, base="HEAD")
    ]
