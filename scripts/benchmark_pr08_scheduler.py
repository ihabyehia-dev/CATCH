"""Synthetic scheduling benchmark; does not exercise real mutation execution."""

from __future__ import annotations

import statistics
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait


def run(workers: int, durations: list[float]) -> float:
    start = time.perf_counter()
    if workers == 1:
        for delay in durations:
            time.sleep(delay)
    else:
        pending = {}
        values = iter(durations)
        with ThreadPoolExecutor(max_workers=workers) as pool:

            def submit() -> None:
                try:
                    delay = next(values)
                except StopIteration:
                    return
                pending[pool.submit(time.sleep, delay)] = None

            for _ in range(min(workers, len(durations))):
                submit()
            while pending:
                done, _ = wait(tuple(pending), return_when=FIRST_COMPLETED)
                for future in done:
                    pending.pop(future)
                    future.result()
                    submit()
    return time.perf_counter() - start


def main() -> None:
    for name, delays in {
        "short": [0.005] * 24,
        "medium": [0.025] * 24,
        "uneven": [0.12, *([0.005] * 23)],
    }.items():
        samples = {
            w: statistics.median(run(w, delays) for _ in range(3)) for w in (1, 2, 4, 8)
        }
        print(
            name,
            " ".join(
                f"workers={w}: {samples[w]:.4f}s ({samples[1] / samples[w]:.2f}x)"
                for w in samples
            ),
        )


if __name__ == "__main__":
    main()
