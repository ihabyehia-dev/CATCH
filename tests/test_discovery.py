"""Tests for discovery, ignore rules and symlink policy."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from catch.errors import InvalidPathReason, InvalidRepositoryError
from catch.lens.discovery import (
    DEFAULT_IGNORED_DIRECTORIES,
    DiscoveryOptions,
    discover_python_files,
    validate_root,
)
from catch.lens.models import DiagnosticCategory
from conftest import write


def find(root: Path, options: DiscoveryOptions | None = None) -> tuple[Path, ...]:
    return discover_python_files(root, options or DiscoveryOptions()).files


def make_symlink(link: Path, target: Path, *, is_dir: bool = False) -> None:
    try:
        link.symlink_to(target, target_is_directory=is_dir)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable on this platform")


def test_finds_nested_python_files(tmp_path):
    for name in ["app.py", "pkg/__init__.py", "pkg/sub/mod.py", "pkg/notes.txt"]:
        write(tmp_path, name, "")
    assert [path.name for path in find(tmp_path)] == ["app.py", "__init__.py", "mod.py"]


def test_results_are_sorted(tmp_path):
    for name in ["z.py", "a.py", "m/b.py", "m/a.py"]:
        write(tmp_path, name, "")
    assert [path.relative_to(tmp_path).as_posix() for path in find(tmp_path)] == [
        "a.py",
        "m/a.py",
        "m/b.py",
        "z.py",
    ]


def test_every_documented_ignored_directory_is_skipped(tmp_path):
    for name in sorted(DEFAULT_IGNORED_DIRECTORIES):
        write(tmp_path, f"{name}/ignored.py", "x = 1\n")
    write(tmp_path, "kept.py", "x = 1\n")
    assert [path.name for path in find(tmp_path)] == ["kept.py"]


def test_egg_info_is_ignored(tmp_path):
    write(tmp_path, "pkg.egg-info/metadata.py", "")
    write(tmp_path, "kept.py", "")
    assert [path.name for path in find(tmp_path)] == ["kept.py"]


def test_custom_ignore_options(tmp_path):
    write(tmp_path, "vendor/lib.py", "")
    write(tmp_path, "app.py", "")
    assert [
        path.name
        for path in find(
            tmp_path, DiscoveryOptions(ignored_directory_names=frozenset({"vendor"}))
        )
    ] == ["app.py"]


def test_empty_directory(tmp_path):
    result = discover_python_files(tmp_path, DiscoveryOptions())
    assert result.files == result.skipped_paths == result.diagnostics == ()


def test_file_symlink_inside_root_is_reported_not_followed(tmp_path):
    write(tmp_path, "real.py", "")
    make_symlink(tmp_path / "link.py", tmp_path / "real.py")
    result = discover_python_files(tmp_path, DiscoveryOptions())
    assert [path.name for path in result.files] == ["real.py"]
    assert result.skipped_paths == ("link.py",)
    assert result.diagnostics[0].category is DiagnosticCategory.SKIPPED_SYMLINK


def test_symlink_outside_root_is_skipped(tmp_path):
    outside = write(tmp_path, "outside-target.py", "")
    repo = tmp_path / "repo"
    repo.mkdir()
    make_symlink(repo / "escape.py", outside)
    result = discover_python_files(repo, DiscoveryOptions())
    assert result.files == ()
    assert result.skipped_paths == ("escape.py",)
    assert "outside the repository root" in result.diagnostics[0].message


def test_directory_symlink_is_not_followed(tmp_path):
    outside = tmp_path / "outside"
    write(outside, "hidden.py", "")
    repo = tmp_path / "repo"
    repo.mkdir()
    make_symlink(repo / "linked", outside, is_dir=True)
    result = discover_python_files(repo, DiscoveryOptions())
    assert result.files == ()
    assert result.skipped_paths == ("linked",)


def test_validate_root_rejects_file(tmp_path):
    target = write(tmp_path, "file.py", "")
    with pytest.raises(InvalidRepositoryError) as excinfo:
        validate_root(target)
    assert excinfo.value.reason is InvalidPathReason.NOT_A_DIRECTORY


def test_validate_root_rejects_missing_path(tmp_path):
    with pytest.raises(InvalidRepositoryError) as excinfo:
        validate_root(tmp_path / "does-not-exist")
    assert excinfo.value.reason is InvalidPathReason.NOT_FOUND


@pytest.mark.skipif(
    not hasattr(os, "geteuid") or os.geteuid() == 0,
    reason="POSIX non-root permission test",
)
def test_unreadable_directory_is_reported(tmp_path):
    blocked = tmp_path / "blocked"
    write(blocked, "inside.py", "")
    blocked.chmod(0o000)
    try:
        result = discover_python_files(tmp_path, DiscoveryOptions())
    finally:
        blocked.chmod(0o755)
    assert result.files == ()
    assert result.diagnostics[0].category is DiagnosticCategory.UNREADABLE_DIRECTORY


def test_symlink_loop_is_reported(tmp_path):
    link = tmp_path / "loop.py"
    make_symlink(link, link)
    result = discover_python_files(tmp_path, DiscoveryOptions())
    assert result.files == ()
    assert result.skipped_paths == ("loop.py",)
    with pytest.raises(InvalidRepositoryError):
        validate_root(link)


def test_broken_symlink_is_reported(tmp_path):
    make_symlink(tmp_path / "broken.py", tmp_path / "missing")
    result = discover_python_files(tmp_path, DiscoveryOptions())
    assert result.skipped_paths == ("broken.py",)


def test_root_with_null_is_rejected():
    with pytest.raises(InvalidRepositoryError):
        validate_root("bad\x00path")


def test_negative_limit_rejected():
    with pytest.raises(ValueError):
        DiscoveryOptions(max_file_bytes=-1)


def test_relative_root_is_resolved(tmp_path, monkeypatch):
    write(tmp_path, "repo/nested/mod.py", "")
    monkeypatch.chdir(tmp_path)
    result = discover_python_files(Path("repo"), DiscoveryOptions())
    assert result.files == ((tmp_path / "repo/nested/mod.py").resolve(),)


def test_ignored_root_name_is_still_walked(tmp_path):
    root = tmp_path / "build"
    write(root, "main.py", "")
    write(root, "nested/build/ignored.py", "")
    assert [path.name for path in find(root)] == ["main.py"]


def test_discovery_does_not_read_source(tmp_path, monkeypatch):
    write(tmp_path, "source.py", "raise SystemExit('must not execute')\n")

    def forbidden(*args, **kwargs):
        raise AssertionError("discovery must not read file contents")

    monkeypatch.setattr(Path, "read_bytes", forbidden)
    monkeypatch.setattr(Path, "read_text", forbidden)
    assert [path.name for path in find(tmp_path)] == ["source.py"]


def test_inaccessible_entry_is_reported_without_absolute_path(tmp_path, monkeypatch):
    inaccessible = write(tmp_path, "locked.py", "")
    write(tmp_path, "valid.py", "")
    original = Path.lstat

    def lstat(path):
        if path == inaccessible:
            raise PermissionError(13, "Permission denied", str(path))
        return original(path)

    monkeypatch.setattr(Path, "lstat", lstat)
    result = discover_python_files(tmp_path, DiscoveryOptions())
    assert [path.name for path in result.files] == ["valid.py"]
    assert result.diagnostics[0].category is DiagnosticCategory.UNREADABLE
    assert result.diagnostics[0].path == "locked.py"
    assert str(tmp_path) not in result.diagnostics[0].message


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="POSIX FIFO required")
def test_discovery_ignores_non_regular_files(tmp_path):
    os.mkfifo(tmp_path / "pipe.py")
    assert find(tmp_path) == ()


@pytest.mark.skipif(os.name != "nt", reason="Windows junction required")
def test_windows_junction_is_not_followed(tmp_path):
    import subprocess

    outside = tmp_path / "outside"
    write(outside, "hidden.py", "")
    repo = tmp_path / "repo"
    repo.mkdir()
    junction = repo / "linked"
    result = subprocess.run(
        ["cmd.exe", "/d", "/c", "mklink", "/J", str(junction), str(outside)],
        capture_output=True,
        check=False,
        timeout=15,
    )
    if result.returncode:
        pytest.skip("directory junctions unavailable on this volume")
    try:
        assert junction.is_junction()
        discovered = discover_python_files(repo, DiscoveryOptions())
        assert discovered.files == ()
        assert discovered.skipped_paths == ("linked",)
        assert discovered.diagnostics[0].category is DiagnosticCategory.SKIPPED_SYMLINK
    finally:
        junction.rmdir()


def test_exact_entry_budget_is_complete(tmp_path):
    write(tmp_path, "a.py", "")
    write(tmp_path, "b.py", "")
    result = discover_python_files(tmp_path, DiscoveryOptions(max_entries=2))
    assert [item.name for item in result.files] == ["a.py", "b.py"]
    assert result.diagnostics == ()


def test_wide_directory_is_not_arbitrarily_truncated(tmp_path):
    for name in ("b.py", "a.py", "c.py"):
        write(tmp_path, name, "")
    result = discover_python_files(tmp_path, DiscoveryOptions(max_entries=2))
    assert result.files == ()
    assert len(result.diagnostics) == 1
    assert result.diagnostics[0].category is DiagnosticCategory.RESOURCE_LIMIT
    assert result.diagnostics[0].path == "."


def test_global_budget_retains_completed_directories(tmp_path):
    write(tmp_path, "a.py", "")
    write(tmp_path, "pkg/one.py", "")
    write(tmp_path, "pkg/two.py", "")
    result = discover_python_files(tmp_path, DiscoveryOptions(max_entries=3))
    assert [item.name for item in result.files] == ["a.py"]
    assert result.diagnostics[0].category is DiagnosticCategory.RESOURCE_LIMIT
    assert result.diagnostics[0].path == "pkg"


def test_ignored_and_non_python_entries_count_toward_budget(tmp_path):
    write(tmp_path, ".git/ignored.py", "")
    write(tmp_path, "notes.txt", "")
    write(tmp_path, "a.py", "")
    result = discover_python_files(tmp_path, DiscoveryOptions(max_entries=2))
    assert result.files == ()
    assert result.diagnostics[0].category is DiagnosticCategory.RESOURCE_LIMIT


@pytest.mark.parametrize("limit", [0, -1, 10_000_001])
def test_invalid_entry_budget_rejected(limit):
    with pytest.raises(ValueError, match="max_entries"):
        DiscoveryOptions(max_entries=limit)
