"""Phase 4 evidence validation and conservative fallback regressions."""

import json
from pathlib import Path

import pytest

from catch.runtime.enums import ExecutionOutcome
from catch.runtime.models import ExecutionResult
from catch.scope.coverage import CoverageResult
from catch.selection.evidence import (
    build_evidence,
    fingerprint,
    load_evidence,
    write_evidence,
)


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


def _coverage_result(
    tests: list[tuple[str, float]],
    test_files: dict[str, tuple[str, ...]] | None = None,
    *,
    exit_code: int = 0,
    report_complete: bool = True,
    outcome: ExecutionOutcome = ExecutionOutcome.SUCCESS,
) -> CoverageResult:
    return CoverageResult(
        execution=ExecutionResult(outcome=outcome, exit_code=exit_code, backend="test"),
        tests=tuple(
            {
                "nodeid": nodeid,
                "outcome": "passed",
                "duration_seconds": duration,
                "message": "",
            }
            for nodeid, duration in tests
        ),
        report_complete=report_complete,
        test_files=tuple((test_files or {}).items()),
    )


def test_build_evidence_matches_sorted_reference_and_preserves_identity(
    tmp_path: Path,
) -> None:
    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")
    tests = [
        ("tests/test_b.py::test_second", 0.25),
        ("tests/test_a.py::test_first", 0.125),
        ("tests/test_c.py::test_third", 0.0),
    ]
    observed = {
        "tests/test_b.py::test_second": ("app.py", "lib.py"),
        "tests/test_a.py::test_first": ("app.py",),
    }
    result = _coverage_result(tests, observed)

    evidence = build_evidence(tmp_path, result)

    expected_tests = {
        "tests/test_a.py::test_first": {
            "files": ["app.py"],
            "duration_seconds": 0.125,
        },
        "tests/test_b.py::test_second": {
            "files": ["app.py", "lib.py"],
            "duration_seconds": 0.25,
        },
        "tests/test_c.py::test_third": {
            "files": [],
            "duration_seconds": 0.0,
        },
    }
    assert evidence["schema_version"] == 1
    assert evidence["complete"] is True
    assert evidence["tests"] == expected_tests
    assert list(evidence["tests"]) == sorted(expected_tests)
    assert evidence["source_manifest"] == ["app.py"]
    assert len(evidence["fingerprint"]) == 64
    assert len(evidence["stable_fingerprint"]) == 64


def test_build_evidence_large_collection_is_linear_and_ordered(
    tmp_path: Path,
) -> None:
    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")
    count = 3000
    tests = [
        (f"tests/test_{index % 17}.py::test_{index}", index / 1000.0)
        for index in range(count - 1, -1, -1)
    ]
    observed = {
        f"tests/test_{index % 17}.py::test_{index}": ("app.py",)
        for index in range(0, count, 10)
    }

    evidence = build_evidence(tmp_path, _coverage_result(tests, observed))

    expected_names = sorted(nodeid for nodeid, _ in tests)
    assert list(evidence["tests"]) == expected_names
    assert len(evidence["tests"]) == count
    for nodeid, duration in tests:
        record = evidence["tests"][nodeid]
        assert record["duration_seconds"] == duration
        assert record["files"] == list(observed.get(nodeid, ()))
    assert evidence["tests"]["tests/test_0.py::test_0"]["files"] == ["app.py"]
    assert evidence["tests"]["tests/test_0.py::test_17"]["files"] == []


@pytest.mark.parametrize(
    ("tests", "test_files", "message"),
    [
        (
            [("tests/test_a.py::test_x", 0.1), ("tests/test_a.py::test_x", 0.2)],
            {},
            "Invalid test collection",
        ),
        (
            [("collection:tests/test_a.py", 0.0)],
            {},
            "Invalid test collection",
        ),
        (
            [("tests/test_a.py::test_x", 0.1)],
            {"tests/test_a.py::test_unknown": ("app.py",)},
            "Coverage references unknown test",
        ),
    ],
)
def test_build_evidence_rejects_invalid_collections(
    tmp_path: Path,
    tests: list[tuple[str, float]],
    test_files: dict[str, tuple[str, ...]],
    message: str,
) -> None:
    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")

    with pytest.raises(ValueError, match=message):
        build_evidence(tmp_path, _coverage_result(tests, test_files))


def test_build_evidence_requires_complete_passing_collection(
    tmp_path: Path,
) -> None:
    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")

    with pytest.raises(ValueError, match="complete passing full-suite"):
        build_evidence(
            tmp_path,
            _coverage_result(
                [("tests/test_a.py::test_x", 0.1)],
                report_complete=False,
                outcome=ExecutionOutcome.FAILED,
            ),
        )
    with pytest.raises(ValueError, match="complete passing full-suite"):
        build_evidence(
            tmp_path,
            _coverage_result(
                [("tests/test_a.py::test_x", 0.1)],
                exit_code=1,
                outcome=ExecutionOutcome.FAILED,
            ),
        )
    failed = CoverageResult(
        execution=ExecutionResult(
            outcome=ExecutionOutcome.SUCCESS, exit_code=0, backend="test"
        ),
        tests=(
            {
                "nodeid": "tests/test_a.py::test_x",
                "outcome": "failed",
                "duration_seconds": 0.1,
                "message": "boom",
            },
        ),
        report_complete=True,
    )
    with pytest.raises(ValueError, match="All collected tests must pass"):
        build_evidence(tmp_path, failed)
