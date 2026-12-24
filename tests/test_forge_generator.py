from pathlib import Path

import pytest

from catch.forge.generator import ForgeError, generate_module


def make_project(tmp_path: Path, source: str) -> Path:
    (tmp_path / "calculator.py").write_text(source, encoding="utf-8")
    return tmp_path


def test_generation_is_deterministic(tmp_path: Path):
    root = make_project(
        tmp_path,
        "def add(a: int, b: int) -> int:\n    return a + b\n",
    )

    first = generate_module(root, "calculator.py")
    second = generate_module(root, "calculator.py")

    assert first.to_dict() == second.to_dict()
    assert first.syntax_valid
    assert first.source_sha256
    assert first.destination.startswith("tests/")


def test_rejects_path_traversal(tmp_path: Path):
    with pytest.raises(ForgeError):
        generate_module(tmp_path, "../outside.py")


def test_rejects_destination_outside_tests(tmp_path: Path):
    root = make_project(
        tmp_path,
        "def add(a: int, b: int) -> int:\n    return a + b\n",
    )

    with pytest.raises(ForgeError):
        generate_module(
            root,
            "calculator.py",
            destination="outside.py",
        )


def test_rejects_invalid_python(tmp_path: Path):
    root = make_project(
        tmp_path,
        "def broken(:\n    pass\n",
    )

    with pytest.raises(ForgeError):
        generate_module(root, "calculator.py")


def test_generates_candidates_for_simple_function(tmp_path: Path):
    root = make_project(
        tmp_path,
        "def add(a: int, b: int) -> int:\n    return a + b\n",
    )

    result = generate_module(root, "calculator.py")

    assert result.syntax_valid
    assert len(result.candidates) > 0
    assert not result.unsupported
    assert all(candidate.code for candidate in result.candidates)
