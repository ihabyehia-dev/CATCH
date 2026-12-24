"""Phase 4 evidence validation and conservative fallback regressions."""

import json
from pathlib import Path

import pytest

from catch.selection.evidence import fingerprint, load_evidence, write_evidence


def test_fingerprint_changes(tmp_path: Path) -> None:
    path = tmp_path / "sample.py"
    path.write_text("x = 1")
    before = fingerprint(tmp_path)
    path.write_text("x = 2")
    assert fingerprint(tmp_path) != before


def test_fingerprint_rejects_symlink(tmp_path: Path) -> None:
    target = tmp_path / "source.py"
    target.write_text("x = 1")
    link = tmp_path / "alias.py"
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink unavailable")
    with pytest.raises(ValueError, match="Symlink"):
        fingerprint(tmp_path)


def test_cache_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "evidence.json"
    payload = {
        "schema_version": 1,
        "complete": True,
        "fingerprint": "abc",
        "tests": {
            "tests/test_a.py::test_a": {"files": ["src/a.py"], "duration_seconds": 0.2}
        },
    }
    write_evidence(path, payload)
    assert load_evidence(path) == payload


def test_cache_rejects_traversal(tmp_path: Path) -> None:
    path = tmp_path / "evidence.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "complete": True,
                "fingerprint": "abc",
                "tests": {"a": {"files": ["../secret"], "duration_seconds": 0.1}},
            }
        )
    )
    with pytest.raises(ValueError, match="coverage paths"):
        load_evidence(path)


def test_stable_fingerprint_preserves_source_edits(tmp_path: Path) -> None:
    src = tmp_path / "src" / "pkg"
    src.mkdir(parents=True)
    source = src / "module.py"
    source.write_text("value = 1")
    tests = tmp_path / "tests"
    tests.mkdir()
    test = tests / "test_module.py"
    test.write_text("def test_value(): pass")
    before = fingerprint(tmp_path, stable_only=True)
    source.write_text("value = 2")
    assert fingerprint(tmp_path, stable_only=True) == before
    test.write_text("def test_value(): assert True")
    assert fingerprint(tmp_path, stable_only=True) != before


def test_write_is_atomic_and_rejects_symlink(tmp_path: Path) -> None:
    target = tmp_path / "real.json"
    link = tmp_path / "link.json"
    target.write_text("original")
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink unavailable")
    with pytest.raises(ValueError, match="Unsafe"):
        write_evidence(link, {})
    assert target.read_text() == "original"
