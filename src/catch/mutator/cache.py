"""Bounded, content-addressed in-process cache for mutation-site discovery.

Only pure AST collection is cached. Pytest results, baseline validation, and
execution outcomes are never cached because external state can affect them.
"""

from __future__ import annotations

from functools import lru_cache

from catch.mutator.operators import MutantSpec, collect_mutants


@lru_cache(maxsize=128)
def _collect_cached(
    source: str, file: str, max_sites: int
) -> tuple[tuple[MutantSpec, ...], bool, int]:
    return collect_mutants(source, file, max_sites=max_sites)


def collect_mutants_incrementally(
    source: str, file: str, *, max_sites: int = 1000
) -> tuple[tuple[MutantSpec, ...], bool, int]:
    """Reuse collection only for identical source, path and collection budget.

    Python's LRU retains at most 128 distinct inputs; edits automatically miss.
    No filesystem timestamps, mutable global test state, or pickle data are used.
    """
    return _collect_cached(source, file, max_sites)


def clear_collection_cache() -> None:
    """Explicitly clear cached collections, useful for tests and long-lived hosts."""
    _collect_cached.cache_clear()
