"""Incremental mutation-site collection must invalidate on every relevant input."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from catch.mutator.cache import clear_collection_cache, collect_mutants_incrementally
from catch.mutator.operators import collect_mutants


@pytest.fixture(autouse=True)
def reset_cache() -> None:
    clear_collection_cache()
    yield
    clear_collection_cache()


def test_identical_input_collects_once() -> None:
    source = "def answer():\n    return 1\n"
    with patch("catch.mutator.cache.collect_mutants", wraps=collect_mutants) as collect:
        first = collect_mutants_incrementally(source, "src/a.py", max_sites=10)
        second = collect_mutants_incrementally(source, "src/a.py", max_sites=10)
    assert first == second
    assert collect.call_count == 1


def test_source_edits_invalidate_cache() -> None:
    with patch("catch.mutator.cache.collect_mutants", wraps=collect_mutants) as collect:
        first = collect_mutants_incrementally("def f():\n    return 1\n", "src/a.py")
        second = collect_mutants_incrementally("def f():\n    return 2\n", "src/a.py")
    assert first != second
    assert collect.call_count == 2


def test_path_and_budget_are_part_of_key() -> None:
    source = "def f():\n    return 1\n"
    with patch("catch.mutator.cache.collect_mutants", wraps=collect_mutants) as collect:
        collect_mutants_incrementally(source, "src/a.py", max_sites=1)
        collect_mutants_incrementally(source, "src/b.py", max_sites=1)
        collect_mutants_incrementally(source, "src/a.py", max_sites=2)
    assert collect.call_count == 3


def test_invalid_source_not_cached() -> None:
    with patch("catch.mutator.cache.collect_mutants", wraps=collect_mutants) as collect:
        for _ in range(2):
            with pytest.raises(ValueError):
                collect_mutants_incrementally("def broken(:", "src/a.py")
    assert collect.call_count == 2
