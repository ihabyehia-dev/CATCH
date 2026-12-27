"""Benchmark PR 5 collection versus PR 6 cold/warm collection.

Run from the repository root with the project's Python environment.
This isolates AST mutation-site discovery; it is not an end-to-end speedup claim.
"""

from __future__ import annotations

import json
import statistics
import time
from collections.abc import Callable

from catch.mutator.cache import clear_collection_cache, collect_mutants_incrementally
from catch.mutator.operators import collect_mutants

REPEATS = 25
MAX_SITES = 1000
FILE = "src/benchmark_module.py"
SOURCE = "\n".join(
    f"def operation_{index}(value):\n"
    f"    if value > {index}:\n"
    f"        return value + {index}\n"
    f"    return value - {index}\n"
    for index in range(100)
)


def measure(call: Callable[[], object]) -> float:
    start = time.perf_counter()
    call()
    return time.perf_counter() - start


def main() -> None:
    original = collect_mutants(SOURCE, FILE, max_sites=MAX_SITES)
    clear_collection_cache()
    cold = measure(
        lambda: collect_mutants_incrementally(SOURCE, FILE, max_sites=MAX_SITES)
    )
    assert collect_mutants_incrementally(SOURCE, FILE, max_sites=MAX_SITES) == original

    direct_times = [
        measure(lambda: collect_mutants(SOURCE, FILE, max_sites=MAX_SITES))
        for _ in range(REPEATS)
    ]
    warm_times = [
        measure(
            lambda: collect_mutants_incrementally(SOURCE, FILE, max_sites=MAX_SITES)
        )
        for _ in range(REPEATS)
    ]

    edited = SOURCE.replace("return value + 0", "return value + 999", 1)
    edited_expected = collect_mutants(edited, FILE, max_sites=MAX_SITES)
    edited_actual = collect_mutants_incrementally(edited, FILE, max_sites=MAX_SITES)
    assert edited_actual == edited_expected
    assert edited_actual != original
    different_path = collect_mutants_incrementally(
        SOURCE, "src/other.py", max_sites=MAX_SITES
    )
    assert different_path == collect_mutants(
        SOURCE, "src/other.py", max_sites=MAX_SITES
    )
    different_budget = collect_mutants_incrementally(SOURCE, FILE, max_sites=20)
    assert different_budget == collect_mutants(SOURCE, FILE, max_sites=20)

    before = statistics.median(direct_times)
    after = statistics.median(warm_times)
    result = {
        "benchmark": "AST mutation-site collection only",
        "repeats": REPEATS,
        "mutant_sites": len(original[0]),
        "pr05_direct_median_ms": round(before * 1000, 4),
        "pr06_cold_ms": round(cold * 1000, 4),
        "pr06_warm_median_ms": round(after * 1000, 4),
        "warm_speedup_percent": round((1 - after / before) * 100, 2),
        "source_edit_invalidation": True,
        "path_invalidation": True,
        "budget_invalidation": True,
        "collection_equivalence": True,
        "note": "Microbenchmark only; repeated collection in one Python process. No pytest execution is cached.",
    }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
