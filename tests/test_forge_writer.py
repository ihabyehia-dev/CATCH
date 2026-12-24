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

    def competing_write(source, destination):
        destination = Path(destination)
        destination.write_text("another process\n", encoding="utf-8")
        return original_link(source, destination)

    with (
        patch.object(writer.os, "link", side_effect=competing_write),
        pytest.raises(ForgeError),
    ):
        write_generated(tmp_path, generated)

    target = tmp_path / generated.destination
    assert target.read_text(encoding="utf-8") == "another process\n"
