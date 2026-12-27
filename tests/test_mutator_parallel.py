"""PR 8: parallel mutation scheduling and compatibility checks."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from catch.mutator import engine, run_mutation
from catch.runtime.backends.local import LocalBackend
from catch.runtime.enums import ExecutionOutcome
from catch.runtime.models import ExecutionResult
from catch.testing.pytest_adapter import PytestResult
from catch.testing.pytest_adapter import TestCase as PytestCase


def test_invalid_worker_counts_rejected(tmp_path: Path) -> None:
    for workers in (-1, 0, 17, True, 1.5):
        with pytest.raises(ValueError, match="workers"):
            run_mutation(LocalBackend(), tmp_path, trusted_local=True, workers=workers)


def test_parallel_results_are_ordered_and_bounded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "calc.py").write_text("def f(x):\n    return x + 1\n", encoding="utf-8")
    (tmp_path / "test_calc.py").write_text(
        "def test_ok():\n    assert True\n", encoding="utf-8"
    )
    baseline = PytestResult(
        ExecutionResult(outcome=ExecutionOutcome.SUCCESS, exit_code=0, backend="local"),
        (PytestCase("test_calc.py::test_ok", "passed", 0.01),),
        True,
    )
    monkeypatch.setattr(engine, "run_pytest", lambda *args, **kwargs: baseline)
    active = 0
    peak = 0
    lock = threading.Lock()

    def fake_evaluate(*args: object, **kwargs: object) -> engine._Outcome:
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.02)
        with lock:
            active -= 1
        return engine._Outcome(engine.MutantStatus.SURVIVED, "ok", None, True)

    monkeypatch.setattr(engine, "_evaluate_mutant", fake_evaluate)
    sequential = run_mutation(
        LocalBackend(), tmp_path, files=("calc.py",), trusted_local=True, workers=1
    )
    parallel = run_mutation(
        LocalBackend(), tmp_path, files=("calc.py",), trusted_local=True, workers=3
    )
    assert parallel.baseline_ok
    assert [item.id for item in parallel.results] == [
        item.id for item in sequential.results
    ]
    assert parallel.counts == sequential.counts
    assert parallel.score == sequential.score
    assert parallel.workspace_cleaned
    assert 1 < peak <= 3
    assert parallel.to_dict()["budget"]["workers"] == 3


def test_completion_driven_replenishment_and_stable_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A finished later candidate frees a slot while candidate zero blocks."""
    from concurrent.futures import ThreadPoolExecutor

    (tmp_path / "calc.py").write_text("def f(x):\n    return x + 1\n", encoding="utf-8")
    (tmp_path / "test_calc.py").write_text(
        "def test_ok():\n    assert True\n", encoding="utf-8"
    )
    baseline = PytestResult(
        ExecutionResult(outcome=ExecutionOutcome.SUCCESS, exit_code=0, backend="local"),
        (PytestCase("test_calc.py::test_ok", "passed", 0.01),),
        True,
    )
    monkeypatch.setattr(engine, "run_pytest", lambda *args, **kwargs: baseline)
    started_first = threading.Event()
    release_first = threading.Event()
    third_started = threading.Event()
    lock = threading.Lock()
    active = 0
    peak = 0
    calls = 0

    def fake_evaluate(*args: object, **kwargs: object) -> engine._Outcome:
        nonlocal active, peak, calls
        with lock:
            index = calls
            calls += 1
            active += 1
            peak = max(peak, active)
        try:
            if index == 0:
                started_first.set()
                assert release_first.wait(5)
            elif index == 2:
                third_started.set()
            return engine._Outcome(engine.MutantStatus.SURVIVED, "ok", None, True)
        finally:
            with lock:
                active -= 1

    monkeypatch.setattr(engine, "_evaluate_mutant", fake_evaluate)
    with ThreadPoolExecutor(max_workers=1) as coordinator:
        future = coordinator.submit(
            run_mutation,
            LocalBackend(),
            tmp_path,
            files=("calc.py",),
            trusted_local=True,
            workers=2,
        )
        try:
            assert started_first.wait(5)
            assert third_started.wait(5), "free worker was not replenished"
        finally:
            release_first.set()
        report = future.result(timeout=10)
    assert 1 < peak <= 2
    assert report.results
    assert all(
        result.status == engine.MutantStatus.SURVIVED for result in report.results
    )
    assert report.workspace_cleaned


def test_parallel_worker_failure_propagates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "calc.py").write_text("def f(x):\n    return x + 1\n", encoding="utf-8")
    (tmp_path / "test_calc.py").write_text(
        "def test_ok():\n    assert True\n", encoding="utf-8"
    )
    baseline = PytestResult(
        ExecutionResult(outcome=ExecutionOutcome.SUCCESS, exit_code=0, backend="local"),
        (PytestCase("test_calc.py::test_ok", "passed", 0.01),),
        True,
    )
    monkeypatch.setattr(engine, "run_pytest", lambda *args, **kwargs: baseline)

    def fail(*args: object, **kwargs: object) -> engine._Outcome:
        raise RuntimeError("worker failed")

    monkeypatch.setattr(engine, "_evaluate_mutant", fail)
    with pytest.raises(RuntimeError, match="worker failed"):
        run_mutation(
            LocalBackend(), tmp_path, files=("calc.py",), trusted_local=True, workers=2
        )
