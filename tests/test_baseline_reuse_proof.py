"""Safety proof for reusing passing baseline results without mutant execution."""

from __future__ import annotations

import ast
from pathlib import Path

from catch.mutator.engine import _baseline_reusable_for_unobserved_function


def _make_project(root: Path) -> tuple[ast.AST, ast.AST]:
    (root / "src").mkdir()
    (root / "tests").mkdir()
    original = "def used():\n    return 1\n\ndef unused():\n    return 2\n"
    mutated = "def used():\n    return 1\n\ndef unused():\n    return 3\n"
    (root / "src" / "alpha.py").write_text(original, encoding="utf-8")
    (root / "tests" / "test_alpha.py").write_text(
        "from alpha import used\n\ndef test_used():\n    assert used() == 1\n",
        encoding="utf-8",
    )
    return ast.parse(original), ast.parse(mutated)


def test_unobserved_literal_return_is_reusable(tmp_path: Path) -> None:
    before, after = _make_project(tmp_path)
    assert _baseline_reusable_for_unobserved_function(
        tmp_path, "src/alpha.py", before, after, ("tests/test_alpha.py::test_used",)
    )


def test_changed_imported_function_is_not_reusable(tmp_path: Path) -> None:
    before, _ = _make_project(tmp_path)
    after = ast.parse("def used():\n    return 3\n\ndef unused():\n    return 2\n")
    assert not _baseline_reusable_for_unobserved_function(
        tmp_path, "src/alpha.py", before, after, ("tests/test_alpha.py::test_used",)
    )


def test_changed_signature_is_not_reusable(tmp_path: Path) -> None:
    before, _ = _make_project(tmp_path)
    after = ast.parse("def used():\n    return 1\n\ndef unused(x):\n    return 3\n")
    assert not _baseline_reusable_for_unobserved_function(
        tmp_path, "src/alpha.py", before, after, ("tests/test_alpha.py::test_used",)
    )


def test_unexpected_pytest_config_disables_reuse(tmp_path: Path) -> None:
    before, after = _make_project(tmp_path)
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    assert not _baseline_reusable_for_unobserved_function(
        tmp_path, "src/alpha.py", before, after, ("tests/test_alpha.py::test_used",)
    )


def test_baseline_collection_mismatch_disables_reuse(tmp_path: Path) -> None:
    before, after = _make_project(tmp_path)
    assert not _baseline_reusable_for_unobserved_function(
        tmp_path, "src/alpha.py", before, after, ("tests/test_alpha.py::wrong",)
    )
