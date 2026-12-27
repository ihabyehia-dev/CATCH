
"""Regression tests for mutation-aware test selection."""

from __future__ import annotations

from pathlib import Path

from catch.selection.mutation import select_mutation_tests


def _project(root: Path) -> None:
    """Create two independent literal-only source/test pairs."""
    src = root / "src"
    tests = root / "tests"
    src.mkdir()
    tests.mkdir()

    (src / "alpha.py").write_text(
        "def alpha():\n    return 1\n",
        encoding="utf-8",
    )
    (src / "beta.py").write_text(
        "def beta():\n    return 2\n",
        encoding="utf-8",
    )

    (tests / "test_alpha.py").write_text(
        "from alpha import alpha\n\n"
        "def test_alpha():\n"
        "    assert alpha() == 1\n",
        encoding="utf-8",
    )
    (tests / "test_beta.py").write_text(
        "from beta import beta\n\n"
        "def test_beta():\n"
        "    assert beta() == 2\n",
        encoding="utf-8",
    )


_NODES = (
    "tests/test_alpha.py::test_alpha",
    "tests/test_beta.py::test_beta",
)


def test_selects_only_tests_for_mutated_module(tmp_path: Path) -> None:
    _project(tmp_path)

    decision = select_mutation_tests(
        tmp_path,
        "src/alpha.py",
        baseline_nodes=_NODES,
    )

    assert decision.optimized
    assert decision.selected == ("tests/test_alpha.py::test_alpha",)
    assert decision.excluded == ("tests/test_beta.py::test_beta",)
    assert decision.reasons == ()


def test_rejects_incomplete_baseline_collection(tmp_path: Path) -> None:
    _project(tmp_path)

    decision = select_mutation_tests(
        tmp_path,
        "src/alpha.py",
        baseline_nodes=(_NODES[0],),
    )

    assert decision.status == "fallback"
    assert decision.excluded == ()


def test_rejects_duplicate_baseline_nodes(tmp_path: Path) -> None:
    _project(tmp_path)

    decision = select_mutation_tests(
        tmp_path,
        "src/alpha.py",
        baseline_nodes=(_NODES[0], _NODES[0]),
    )

    assert decision.status == "fallback"


def test_rejects_unrelated_source_file(tmp_path: Path) -> None:
    _project(tmp_path)
    (tmp_path / "src" / "other.py").write_text(
        "def other():\n    return 3\n",
        encoding="utf-8",
    )

    decision = select_mutation_tests(
        tmp_path,
        "src/other.py",
        baseline_nodes=_NODES,
    )

    assert decision.status == "fallback"


def test_rejects_path_traversal(tmp_path: Path) -> None:
    _project(tmp_path)

    decision = select_mutation_tests(
        tmp_path,
        "../outside.py",
        baseline_nodes=_NODES,
    )

    assert decision.status == "fallback"


def test_rejects_unsupported_source_syntax(tmp_path: Path) -> None:
    _project(tmp_path)
    (tmp_path / "src" / "alpha.py").write_text(
        "def alpha(x):\n    return x + 1\n",
        encoding="utf-8",
    )

    decision = select_mutation_tests(
        tmp_path,
        "src/alpha.py",
        baseline_nodes=_NODES,
    )

    assert decision.status == "fallback"


def test_rejects_pytest_configuration(tmp_path: Path) -> None:
    _project(tmp_path)
    (tmp_path / "pytest.ini").write_text(
        "[pytest]\naddopts = -q\n",
        encoding="utf-8",
    )

    decision = select_mutation_tests(
        tmp_path,
        "src/alpha.py",
        baseline_nodes=_NODES,
    )

    assert decision.status == "fallback"
