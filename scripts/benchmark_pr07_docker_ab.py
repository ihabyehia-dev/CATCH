"""Benchmark Docker mutant execution with and without a redundant snapshot.

Run from the repository root with the project environment active.
Requires a running Docker Linux engine and the configured Docker image.
"""

import json
import statistics
import tempfile
import time
from pathlib import Path

from catch.runtime.backends._snapshot import authorized_workspace_snapshot
from catch.runtime.backends.docker import DockerBackend
from catch.runtime.enums import ExecutionOutcome
from catch.runtime.models import ExecutionBudget, ExecutionRequest


def main() -> None:
    backend = DockerBackend()
    if not backend.is_available():
        raise SystemExit("Docker Linux engine unavailable")

    rounds = 4
    timings: dict[str, list[float]] = {"original": [], "optimized": []}
    with tempfile.TemporaryDirectory(prefix="catch-pr07-docker-ab-") as temp:
        source = Path(temp) / "source"
        source.mkdir()
        for directory in range(12):
            folder = source / f"package_{directory:02d}"
            folder.mkdir()
            for index in range(50):
                (folder / f"module_{index:03d}.py").write_text(
                    f"VALUE = {directory * 50 + index}\n" * 10,
                    encoding="utf-8",
                )

        target = source / "package_00" / "module_000.py"
        original_content = target.read_text(encoding="utf-8")
        for round_index in range(rounds):
            order = ("original", "optimized")
            if round_index % 2:
                order = tuple(reversed(order))
            for variant in order:
                start = time.perf_counter()
                with authorized_workspace_snapshot(source) as (prepared, capability):
                    (prepared / "package_00" / "module_000.py").write_text(
                        "VALUE = 999\n", encoding="utf-8"
                    )
                    request = ExecutionRequest(
                        root=prepared,
                        argv=(
                            "python",
                            "-c",
                            "from pathlib import Path; "
                            "print(Path('/workspace/package_00/module_000.py').read_text().strip())",
                        ),
                        budget=ExecutionBudget(timeout_seconds=45),
                    )
                    if variant == "original":
                        result = backend.execute(request)
                    else:
                        result = backend._execute_prepared_snapshot(request, capability)
                    if result.outcome != ExecutionOutcome.SUCCESS:
                        raise RuntimeError(
                            f"{variant} Docker execution failed: "
                            f"{result.outcome}: {result.stderr}"
                        )
                    if result.stdout.strip() != "VALUE = 999":
                        raise RuntimeError(
                            f"{variant} returned unexpected output: {result.stdout!r}"
                        )
                timings[variant].append((time.perf_counter() - start) * 1000)
                if target.read_text(encoding="utf-8") != original_content:
                    raise RuntimeError("Source workspace was modified")
                print(
                    f"round {round_index + 1}/{rounds} {variant}: "
                    f"{timings[variant][-1]:.1f} ms",
                    flush=True,
                )

    medians = {key: statistics.median(values) for key, values in timings.items()}
    print(
        json.dumps(
            {
                "benchmark": "Docker mutation execution, 600 files, outer snapshot and cleanup",
                "rounds_per_variant": rounds,
                "original_median_ms": round(medians["original"], 2),
                "optimized_median_ms": round(medians["optimized"], 2),
                "improvement_percent": round(
                    100 * (1 - medians["optimized"] / medians["original"]), 2
                ),
                "source_preserved": True,
                "note": "Real Docker command; synthetic mutant, not full pytest mutation pipeline.",
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
