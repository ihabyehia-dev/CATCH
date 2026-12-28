import os
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from catch.forge.generator import ForgeError
from catch.forge.models import GeneratedModule
from catch.forge.writer import (
    destination_status,
    validate_generated,
    write_generated,
)


def make_generated(
    destination: str = "tests/generated/test_example.py",
    source: str = "def test_example():\n    assert True\n",
    syntax_valid: bool = True,
) -> GeneratedModule:
    return GeneratedModule(
        module_path="example.py",
        destination=destination,
        candidates=(),
        unsupported=(),
        source_code=source,
        syntax_valid=syntax_valid,
        source_sha256="abc",
    )


def test_writes_new_generated_file(tmp_path: Path):
    result = write_generated(tmp_path, make_generated())

    target = tmp_path / result.path

    assert result.written
    assert not result.collision
    assert not result.replaced
    assert target.read_text(encoding="utf-8") == (
        "def test_example():\n    assert True\n"
    )


def test_rejects_collision_without_overwrite(tmp_path: Path):
    generated = make_generated()
    write_generated(tmp_path, generated)

    with pytest.raises(ForgeError):
        write_generated(tmp_path, generated)

    assert destination_status(tmp_path, generated.destination) == "collision"


def test_explicit_overwrite_replaces_existing_file(tmp_path: Path):
    write_generated(tmp_path, make_generated(source="original\n"))

    result = write_generated(
        tmp_path,
        make_generated(source="replacement\n"),
        overwrite=True,
    )

    assert result.replaced
    assert result.collision
    assert (tmp_path / "tests/generated/test_example.py").read_text(
        encoding="utf-8"
    ) == "replacement\n"


def test_rejects_destination_outside_tests(tmp_path: Path):
    with pytest.raises(ForgeError):
        write_generated(
            tmp_path,
            make_generated(destination="outside.py"),
        )


def test_rejects_invalid_generated_module(tmp_path: Path):
    with pytest.raises(ForgeError):
        write_generated(
            tmp_path,
            make_generated(syntax_valid=False),
        )


def test_rejects_symlink_destination(tmp_path: Path):
    outside = tmp_path.parent / "outside.py"
    outside.write_text("original\n", encoding="utf-8")

    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()

    link = tests_dir / "linked.py"

    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks unavailable on this system")

    with pytest.raises(ForgeError):
        write_generated(
            tmp_path,
            make_generated(destination="tests/linked.py"),
            overwrite=True,
        )

    assert outside.read_text(encoding="utf-8") == "original\n"


def test_validation_rejects_empty_paths(tmp_path: Path):
    backend = Mock()

    with pytest.raises(ForgeError, match="No generated test paths"):
        validate_generated(backend, tmp_path, ())

    backend.execute.assert_not_called()


def test_validation_rejects_missing_file(tmp_path: Path):
    backend = Mock()

    with pytest.raises(ForgeError, match="does not exist"):
        validate_generated(
            backend,
            tmp_path,
            ("tests/generated/test_missing.py",),
        )

    backend.execute.assert_not_called()


def test_validation_uses_pytest_adapter(tmp_path: Path):
    generated = make_generated()
    write_generated(tmp_path, generated)

    backend = Mock()
    execution_result = Mock()
    execution_result.to_dict.return_value = {"status": "passed"}

    with patch(
        "catch.forge.writer.run_pytest",
        return_value=execution_result,
    ) as adapter:
        result = validate_generated(
            backend,
            tmp_path,
            (generated.destination,),
            trusted_local=True,
        )

    adapter.assert_called_once()
    assert adapter.call_args.args[0] is backend
    assert adapter.call_args.kwargs["args"] == (
        "-q",
        generated.destination,
    )
    assert adapter.call_args.kwargs["trusted_local"] is True
    assert result["status"] == "passed"
    assert result["validated_files"] == [generated.destination]


def test_rejects_collision_created_during_write(tmp_path: Path):
    from catch.forge import writer

    generated = make_generated()
    original_link = writer.os.link

    def competing_write(source, destination, *args, **kwargs):
        if "dst_dir_fd" in kwargs:
            descriptor = os.open(
                destination,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                0o600,
                dir_fd=kwargs["dst_dir_fd"],
            )
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                stream.write("another process\n")
        else:
            Path(destination).write_text("another process\n", encoding="utf-8")
        return original_link(source, destination, *args, **kwargs)

    with (
        patch.object(writer.os, "link", side_effect=competing_write),
        pytest.raises(ForgeError),
    ):
        write_generated(tmp_path, generated)

    target = tmp_path / generated.destination
    assert target.read_text(encoding="utf-8") == "another process\n"


def _create_directory_link(link: Path, target: Path) -> bool:
    if os.name == "nt":
        try:
            import _winapi
        except ImportError:
            return False
        try:
            _winapi.CreateJunction(str(target), str(link))
        except OSError:
            return False
        return True
    try:
        link.symlink_to(target, target_is_directory=True)
    except (OSError, NotImplementedError):
        return False
    return True


def test_write_rejects_parent_link_created_after_status_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from catch.forge import writer

    tests = tmp_path / "tests"
    tests.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    generated = make_generated()
    original_status = writer.destination_status
    link_created: list[bool] = []

    def raced_status(root: Path | str, destination: str) -> str:
        status = original_status(root, destination)
        link_created.append(_create_directory_link(tests / "generated", outside))
        return status

    monkeypatch.setattr(writer, "destination_status", raced_status)
    failed = False
    try:
        write_generated(tmp_path, generated)
    except ForgeError:
        failed = True

    if not link_created or not link_created[0]:
        pytest.skip("Directory links unavailable on this system")
    assert failed
    assert list(outside.iterdir()) == []


def test_write_detects_parent_swap_after_directory_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from catch.forge import writer

    parent = tmp_path / "tests" / "generated"
    parent.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    generated = make_generated()
    original_open = writer._open_destination
    swapped: list[bool] = []

    def open_then_attempt_swap(resolved: Path, relative: str):
        destination = original_open(resolved, relative)
        moved = parent.with_name("generated-moved")
        try:
            parent.rename(moved)
        except OSError:
            swapped.append(False)
            return destination
        if _create_directory_link(parent, outside):
            swapped.append(True)
        else:
            moved.rename(parent)
            swapped.append(False)
        return destination

    monkeypatch.setattr(writer, "_open_destination", open_then_attempt_swap)
    failed = False
    outcome = None
    try:
        outcome = write_generated(tmp_path, generated)
    except ForgeError:
        failed = True

    assert len(swapped) == 1
    if swapped[0]:
        assert failed
    else:
        assert not failed
        assert outcome is not None
        assert outcome.written
        assert (parent / "test_example.py").is_file()
    assert list(outside.iterdir()) == []


@pytest.mark.parametrize("existing", [False, True])
def test_write_cleans_up_or_restores_when_post_write_check_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, existing: bool
) -> None:
    from catch.forge import writer

    target = tmp_path / "tests" / "generated" / "test_example.py"
    target.parent.mkdir(parents=True)
    if existing:
        target.write_text("original\n", encoding="utf-8")
    original_open = writer._open_destination

    def wrap_destination(resolved: Path, relative: str):
        destination = original_open(resolved, relative)
        real_check = destination.path_matches_pinned
        calls = {"count": 0}

        def check() -> bool:
            calls["count"] += 1
            if calls["count"] == 3:
                return False
            return real_check()

        destination.path_matches_pinned = check
        return destination

    monkeypatch.setattr(writer, "_open_destination", wrap_destination)

    with pytest.raises(ForgeError, match="changed during write"):
        write_generated(
            tmp_path,
            make_generated(source="replacement\n"),
            overwrite=existing,
        )

    if existing:
        assert target.read_text(encoding="utf-8") == "original\n"
        assert sorted(path.name for path in target.parent.iterdir()) == [
            "test_example.py"
        ]
    else:
        assert not target.exists()
        assert list(target.parent.iterdir()) == []


def test_overwrite_preserves_existing_file_when_backup_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from catch.forge import writer

    target = tmp_path / "tests" / "generated" / "test_example.py"
    target.parent.mkdir(parents=True)
    target.write_text("original\n", encoding="utf-8")
    original_open = writer._open_destination

    def wrap_destination(resolved: Path, relative: str):
        destination = original_open(resolved, relative)

        def deny_backup(source: str, backup: str, expected: os.stat_result) -> None:
            raise OSError("backup denied")

        destination.link_backup = deny_backup
        return destination

    monkeypatch.setattr(writer, "_open_destination", wrap_destination)

    with pytest.raises(ForgeError, match="safely replaced"):
        write_generated(
            tmp_path,
            make_generated(source="replacement\n"),
            overwrite=True,
        )

    assert target.read_text(encoding="utf-8") == "original\n"
    assert sorted(path.name for path in target.parent.iterdir()) == ["test_example.py"]


def test_write_rejects_non_directory_parent_component(tmp_path: Path) -> None:
    tests = tmp_path / "tests"
    tests.mkdir()
    blocker = tests / "generated"
    blocker.write_text("not a directory\n", encoding="utf-8")
    generated = make_generated()

    assert destination_status(tmp_path, generated.destination) == "blocked"
    with pytest.raises(ForgeError):
        write_generated(tmp_path, generated)
    assert blocker.read_text(encoding="utf-8") == "not a directory\n"


@pytest.mark.skipif(os.name != "nt", reason="Windows junction regression")
def test_write_rejects_windows_junction_destination_component(
    tmp_path: Path,
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    tests = tmp_path / "tests"
    if not _create_directory_link(tests, outside):
        pytest.skip("Junction creation unavailable on this system")
    generated = make_generated()

    assert destination_status(tmp_path, generated.destination) == "blocked"
    with pytest.raises(ForgeError):
        write_generated(tmp_path, generated)
    assert list(outside.iterdir()) == []


def test_overwrite_fails_closed_when_backup_identity_differs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from catch.forge import writer

    target = tmp_path / "tests" / "generated" / "test_example.py"
    target.parent.mkdir(parents=True)
    target.write_text("original\n", encoding="utf-8")
    original_open = writer._open_destination

    def wrap_destination(resolved: Path, relative: str):
        destination = original_open(resolved, relative)
        real_link = destination.link_backup

        def mismatched_link(source: str, backup: str, expected: os.stat_result) -> None:
            wrong = os.stat_result(
                (
                    expected.st_mode,
                    expected.st_ino + 1,
                    expected.st_dev,
                    expected.st_nlink,
                    expected.st_uid,
                    expected.st_gid,
                    expected.st_size,
                    expected.st_atime,
                    expected.st_mtime,
                    expected.st_ctime,
                )
            )
            real_link(source, backup, wrong)

        destination.link_backup = mismatched_link
        return destination

    monkeypatch.setattr(writer, "_open_destination", wrap_destination)
    with pytest.raises(ForgeError, match="safely replaced"):
        write_generated(
            tmp_path,
            make_generated(source="replacement\n"),
            overwrite=True,
        )
    assert target.read_text(encoding="utf-8") == "original\n"
    assert sorted(path.name for path in target.parent.iterdir()) == ["test_example.py"]


def test_overwrite_detects_target_swap_after_backup_and_removes_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A replacement between backup creation and commit must survive."""
    from catch.forge import writer

    target = tmp_path / "tests" / "generated" / "test_example.py"
    target.parent.mkdir(parents=True)
    target.write_text("original\n", encoding="utf-8")
    original_open = writer._open_destination

    def competing_destination(root: Path, relative: str):
        destination = original_open(root, relative)
        link_backup = destination.link_backup

        def swap_after_backup(name: str, backup: str, expected: os.stat_result) -> None:
            link_backup(name, backup, expected)
            target.unlink()
            target.write_text("third party\n", encoding="utf-8")

        destination.link_backup = swap_after_backup
        return destination

    monkeypatch.setattr(writer, "_open_destination", competing_destination)
    with pytest.raises(ForgeError, match="changed during write"):
        write_generated(
            tmp_path, make_generated(source="new contents\n"), overwrite=True
        )

    assert target.read_text(encoding="utf-8") == "third party\n"
    assert sorted(item.name for item in target.parent.iterdir()) == [target.name]


def test_overwrite_rollback_does_not_clobber_third_party_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Preserve original backup if a third party owns the destination at rollback."""
    from catch.forge import writer

    target = tmp_path / "tests" / "generated" / "test_example.py"
    target.parent.mkdir(parents=True)
    target.write_text("original\n", encoding="utf-8")
    original_open = writer._open_destination

    def competing_destination(root: Path, relative: str):
        destination = original_open(root, relative)
        path_matches = destination.path_matches_pinned
        calls = 0

        def check() -> bool:
            nonlocal calls
            calls += 1
            if calls == 4:
                target.unlink()
                target.write_text("third party\n", encoding="utf-8")
                return False
            return path_matches()

        destination.path_matches_pinned = check
        return destination

    monkeypatch.setattr(writer, "_open_destination", competing_destination)
    with pytest.raises(ForgeError, match="changed during write"):
        write_generated(
            tmp_path, make_generated(source="new contents\n"), overwrite=True
        )

    assert target.read_text(encoding="utf-8") == "third party\n"
    backups = list(target.parent.glob(".catch-forge-backup-*.tmp"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "original\n"


def test_overwrite_when_initially_absent_rejects_concurrent_creator(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Explicit overwrite cannot clobber a new target without an original identity."""
    from catch.forge import writer

    target = tmp_path / "tests" / "generated" / "test_example.py"
    original_open = writer._open_destination

    def competing_destination(root: Path, relative: str):
        destination = original_open(root, relative)
        create_temp = destination.create_temp

        def create_with_race():
            result = create_temp()
            target.write_text("third party\n", encoding="utf-8")
            return result

        destination.create_temp = create_with_race
        return destination

    monkeypatch.setattr(writer, "_open_destination", competing_destination)
    with pytest.raises(ForgeError, match="changed during write"):
        write_generated(
            tmp_path, make_generated(source="new contents\n"), overwrite=True
        )

    assert target.read_text(encoding="utf-8") == "third party\n"
    assert sorted(item.name for item in target.parent.iterdir()) == [target.name]
