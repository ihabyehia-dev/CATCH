"""Phase 7 Mutator tests: AST operators, snapshot isolation and scoring."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from catch.mutator import (
    MutantSpec,
    MutantStatus,
    MutationOperator,
    apply_mutant,
    collect_mutants,
    run_mutation,
)
from catch.runtime.backends.local import LocalBackend
from catch.runtime.enums import ExecutionOutcome
from catch.runtime.models import ExecutionRequest, ExecutionResult
from conftest import write

_NO_CACHE = ("-q", "-p", "no:cacheprovider")


def test_cached_ast_remains_unchanged_across_mutants() -> None:
    import ast

    source = "def add(a, b):\n    return a + b\n"
    specs, _, _ = collect_mutants(source, "calc.py")
    original_tree = ast.parse(source, filename="calc.py")
    original_dump = ast.dump(original_tree)
    assert len(specs) >= 2
    for spec in specs:
        mutated = apply_mutant(source, spec, original_tree=original_tree)
        assert mutated is not None
        assert ast.dump(original_tree) == original_dump
        assert ast.dump(ast.parse(mutated)) != original_dump


def _operator_source() -> str:
    return (
        "def logic(a, b, flag=True):\n"
        "    total = a + b - 1 * 2 / 1\n"
        "    same = (a == b and a != 0) or not flag\n"
        "    if not flag:\n"
        "        return total\n"
        "    if a < b:\n"
        "        return None\n"
        "    if a in (1, 2):\n"
        "        return 'small'\n"
        "    return same\n"
    )


def test_collect_mutants_covers_all_operators_with_stable_ids() -> None:
    source = _operator_source()
    specs, truncated, unsupported = collect_mutants(source, "logic.py")
    assert not truncated
    assert unsupported == 0
    assert specs
    assert {spec.operator for spec in specs} == set(MutationOperator)
    identifiers = [spec.id for spec in specs]
    assert len(identifiers) == len(set(identifiers))
    assert all(
        identifier.startswith("m-") and len(identifier) == 14
        for identifier in identifiers
    )
    again, _, _ = collect_mutants(source, "logic.py")
    assert specs == again
    for spec in specs:
        mutated = apply_mutant(source, spec)
        assert mutated is not None, spec
        assert mutated != source
        assert spec.line >= 2
        assert spec.column >= 0
        compile(mutated, "logic.py", "exec")
        payload = spec.to_dict()
        assert payload["id"] == spec.id
        assert payload["operator"] == spec.operator.value


def test_collect_mutants_skips_non_executable_context_and_mutates_methods() -> None:
    source = (
        "GLOBAL = 1 + 2\n"
        "def f(a: int = 1 + 2) -> int:\n"
        "    '''Docstring 1 + 2.'''\n"
        "    return a + 1\n"
        "class Example:\n"
        "    attribute = 1 + 2\n"
        "    def method(self):\n"
        "        return 1 + 2\n"
    )
    specs, truncated, unsupported = collect_mutants(source, "mod.py")
    assert not truncated
    assert unsupported == 0
    source_lines = source.splitlines()
    mutated_lines = {spec.line for spec in specs}
    assert mutated_lines == {4, 8}
    assert source_lines[4 - 1].strip() == "return a + 1"
    assert source_lines[8 - 1].strip() == "return 1 + 2"
    assert all(spec.line not in (1, 2, 3, 6) for spec in specs)


def test_collect_mutants_skips_lambda_body_but_keeps_traversal_aligned() -> None:
    source = "def f(x):\n    g = lambda y: y + 1\n    return x * 2\n"
    specs, _, unsupported = collect_mutants(source, "m.py")
    assert unsupported == 1
    assert {spec.operator for spec in specs} == {
        MutationOperator.RETURN_VALUE,
        MutationOperator.ARITHMETIC,
        MutationOperator.CONSTANT,
    }
    mutated = {spec.kind: apply_mutant(source, spec) for spec in specs}
    assert mutated["binom:Mult->Add"] is not None
    assert "return x + 2" in mutated["binom:Mult->Add"]
    assert "lambda y: y + 1" in mutated["binom:Mult->Add"]
    assert mutated["return:none"] is not None
    assert "return None" in mutated["return:none"]
    assert mutated["constant:int"] is not None
    assert "return x * 3" in mutated["constant:int"]
    assert all("y + 1" in code for code in mutated.values() if code is not None)


def test_constant_mutations_cover_supported_literal_types() -> None:
    source = 'def values():\n    return True, 1, 1.5, "a", ""\n'
    specs, _, _ = collect_mutants(source, "const.py")
    constants = [spec for spec in specs if spec.operator is MutationOperator.CONSTANT]
    assert len(constants) == 5
    replacements = {spec.original: spec.replacement for spec in constants}
    assert replacements["True"] == "False"
    assert replacements["1"] == "0"
    assert replacements["1.5"] == "2.5"
    assert replacements["'a'"] == "''"
    assert replacements["''"] == "'x'"
    for spec in constants:
        code = apply_mutant(source, spec)
        assert code is not None
        assert code != source
        compile(code, "const.py", "exec")


def test_collect_mutants_limits_and_errors() -> None:
    source = _operator_source()
    specs, truncated, _ = collect_mutants(source, "logic.py", max_sites=2)
    assert len(specs) == 2
    assert truncated is True
    with pytest.raises(ValueError):
        collect_mutants(source, "logic.py", max_sites=0)
    with pytest.raises(ValueError):
        collect_mutants("def broken(:\n", "broken.py")


def test_apply_mutant_rejects_invalid_source_and_unmatched_specs() -> None:
    source = "def f(x):\n    return x + 1\n"
    specs, _, _ = collect_mutants(source, "f.py")
    assert apply_mutant("def broken(:\n", specs[0]) is None
    bogus = MutantSpec(
        id="m-000000000000",
        file="f.py",
        line=2,
        column=0,
        operator=MutationOperator.ARITHMETIC,
        original="Add",
        replacement="Sub",
        description="bogus",
        order=999_999,
        kind="binom:Add->Sub",
        detail="Add->Sub",
    )
    assert apply_mutant(source, bogus) is None
    mismatched = MutantSpec(
        id="m-111111111111",
        file="f.py",
        line=2,
        column=0,
        operator=MutationOperator.BOOLEAN,
        original="And",
        replacement="Or",
        description="mismatched kind",
        order=specs[0].order,
        kind="bool:And->Or",
        detail="And->Or",
    )
    assert apply_mutant(source, mismatched) is None


def test_run_mutation_kills_mutants_and_never_modifies_original(tmp_path: Path) -> None:
    source_path = write(
        tmp_path,
        "calc.py",
        "def add(a, b):\n    return a + b\n",
    )
    write(
        tmp_path,
        "test_calc.py",
        "from calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n",
    )
    before = source_path.read_bytes()
    report = run_mutation(
        LocalBackend(),
        tmp_path,
        files=("calc.py",),
        max_mutants=10,
        timeout_seconds=30.0,
        trusted_local=True,
        python_executable=sys.executable,
        baseline_args=_NO_CACHE,
    )
    assert report.baseline_ok
    assert report.error == ""
    assert report.score == 100.0
    assert report.counts["killed"] == 3
    assert report.counts["survived"] == 0
    assert {item.status for item in report.results} == {MutantStatus.KILLED}
    assert all(
        item.tests and item.tests.get("failed", 0) == 1 for item in report.results
    )
    assert report.original_preserved is True
    assert report.workspace_cleaned is True
    assert source_path.read_bytes() == before
    assert report.files == ("calc.py",)
    assert report.total_collected == 3
    payload = report.to_dict()
    assert payload["baseline"]["ok"] is True
    assert payload["score"] == 100.0
    assert "killed + survived" in payload["score_definition"]
    assert json.loads(json.dumps(payload))["results"][0]["status"] == "killed"


def test_run_mutation_reuses_original_ast(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import ast

    source = "def add(a, b):\n    return a + b\n"
    write(tmp_path, "calc.py", source)
    write(
        tmp_path,
        "test_calc.py",
        "from calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n",
    )
    original_parse = ast.parse
    original_parse_count = 0

    def counting_parse(
        source_text: str,
        filename: str = "<unknown>",
        mode: str = "exec",
        **kwargs: object,
    ) -> ast.AST:
        nonlocal original_parse_count
        if source_text == source and filename == "calc.py":
            original_parse_count += 1
        return original_parse(source_text, filename=filename, mode=mode, **kwargs)

    monkeypatch.setattr(ast, "parse", counting_parse)
    report = run_mutation(
        LocalBackend(),
        tmp_path,
        files=("calc.py",),
        max_mutants=10,
        timeout_seconds=30.0,
        trusted_local=True,
        python_executable=sys.executable,
        baseline_args=_NO_CACHE,
    )
    assert report.baseline_ok
    assert report.counts["killed"] == 3
    assert report.original_preserved
    assert report.workspace_cleaned
    # Collection parses once; subsequent mutant application reuses the AST.
    assert original_parse_count == 1


def test_run_mutation_recovers_from_cache_parse_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from catch.mutator import engine
    from catch.mutator.cache import collect_mutants_incrementally

    source = "def add(a, b):\n    return a + b\n"
    write(tmp_path, "calc.py", source)
    write(
        tmp_path,
        "test_calc.py",
        "from calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n",
    )
    calls = 0

    def failing_once(
        source_text: str, file: str, *, max_sites: int = 1000
    ) -> tuple[tuple[MutantSpec, ...], bool, int]:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ValueError("simulated collection parse failure")
        return collect_mutants_incrementally(source_text, file, max_sites=max_sites)

    monkeypatch.setattr(engine, "collect_mutants_incrementally", failing_once)
    options = {
        "files": ("calc.py",),
        "max_mutants": 10,
        "timeout_seconds": 30.0,
        "trusted_local": True,
        "python_executable": sys.executable,
        "baseline_args": _NO_CACHE,
    }
    first = run_mutation(LocalBackend(), tmp_path, **options)
    assert first.baseline_ok
    assert first.total_collected == 0
    assert first.truncated_sites == 1

    second = run_mutation(LocalBackend(), tmp_path, **options)
    assert second.baseline_ok
    assert second.counts["killed"] == 3
    assert second.original_preserved
    assert second.workspace_cleaned
    assert calls == 2


def test_run_mutation_score_uses_precise_denominator_and_budget_skips(
    tmp_path: Path,
) -> None:
    write(tmp_path, "calc.py", "def add(a, b):\n    return a + b\n")
    write(
        tmp_path,
        "test_calc.py",
        "from calc import add\n\ndef test_add():\n    assert add(0, 0) == 0\n",
    )
    report = run_mutation(
        LocalBackend(),
        tmp_path,
        files=("calc.py",),
        max_mutants=10,
        trusted_local=True,
        python_executable=sys.executable,
        baseline_args=_NO_CACHE,
    )
    assert report.baseline_ok
    assert report.counts["killed"] == 1
    assert report.counts["survived"] == 2
    assert report.score == 33.33
    assert report.original_preserved
    assert report.workspace_cleaned

    limited = run_mutation(
        LocalBackend(),
        tmp_path,
        files=("calc.py",),
        max_mutants=1,
        max_per_file=10,
        trusted_local=True,
        python_executable=sys.executable,
        baseline_args=_NO_CACHE,
    )
    assert limited.counts["killed"] == 1
    assert limited.counts["skipped"] == 2
    assert limited.total_collected == 3
    assert limited.score == 100.0
    skipped = [item for item in limited.results if item.status is MutantStatus.SKIPPED]
    assert len(skipped) == 2
    assert all("max_mutants" in item.detail for item in skipped)


def test_run_mutation_stops_when_baseline_is_not_green(tmp_path: Path) -> None:
    write(tmp_path, "calc.py", "def add(a, b):\n    return a + b\n")
    write(
        tmp_path,
        "test_calc.py",
        "from calc import add\n\ndef test_add():\n    assert add(2, 3) == 6\n",
    )
    report = run_mutation(
        LocalBackend(),
        tmp_path,
        files=("calc.py",),
        trusted_local=True,
        python_executable=sys.executable,
        baseline_args=_NO_CACHE,
    )
    assert report.baseline_ok is False
    assert report.score is None
    assert report.results == ()
    assert report.counts["killed"] == 0
    assert "baseline" in report.error.lower()
    assert report.baseline["counts"]["failed"] == 1
    assert report.original_preserved
    assert report.workspace_cleaned


def test_run_mutation_marks_no_change_mutation_invalid(tmp_path: Path) -> None:
    write(tmp_path, "mod.py", "def value():\n    x = 1e308\n    return x\n")
    write(
        tmp_path,
        "test_mod.py",
        "from mod import value\n\ndef test_value():\n    assert value() == 1e308\n",
    )
    report = run_mutation(
        LocalBackend(),
        tmp_path,
        files=("mod.py",),
        max_mutants=1,
        trusted_local=True,
        python_executable=sys.executable,
        baseline_args=_NO_CACHE,
    )
    assert report.baseline_ok
    assert report.total_collected == 2
    assert report.results[0].status is MutantStatus.INVALID
    assert report.results[0].detail == "mutation produced no semantic AST change"
    assert report.counts["invalid"] == 1
    assert report.counts["skipped"] == 1
    assert report.score is None


class _TimeoutAndInvalidBackend:
    name = "fake"

    def __init__(self, baseline_root: Path) -> None:
        self.baseline_root = baseline_root.resolve()
        self.mutant_calls = 0

    def execute(self, request: ExecutionRequest) -> ExecutionResult:
        if request.root.resolve() == self.baseline_root:
            payload = {
                "schema_version": 1,
                "exit_code": 0,
                "tests": [
                    {
                        "nodeid": "test_calc.py::test_add",
                        "outcome": "passed",
                        "duration_seconds": 0.01,
                        "message": "",
                    }
                ],
            }
            stdout = (
                "\nCATCH_PYTEST_REPORT_START_V1\n"
                + json.dumps(payload)
                + "\nCATCH_PYTEST_REPORT_END_V1\n"
            )
            return ExecutionResult(
                outcome=ExecutionOutcome.SUCCESS,
                exit_code=0,
                stdout=stdout,
                backend=self.name,
            )
        self.mutant_calls += 1
        if self.mutant_calls == 1:
            return ExecutionResult(
                outcome=ExecutionOutcome.TIMEOUT,
                backend=self.name,
                stderr="mutant timed out",
            )
        return ExecutionResult(
            outcome=ExecutionOutcome.SUCCESS,
            exit_code=0,
            stdout="not a structured report",
            backend=self.name,
        )


def test_run_mutation_excludes_timed_out_and_execution_error_mutants(
    tmp_path: Path,
) -> None:
    write(tmp_path, "calc.py", "def add(a, b):\n    return a + b\n")
    write(
        tmp_path,
        "test_calc.py",
        "from calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n",
    )
    backend = _TimeoutAndInvalidBackend(tmp_path)
    report = run_mutation(backend, tmp_path, files=("calc.py",), max_mutants=10)
    assert report.backend == "fake"
    assert report.baseline_ok
    assert report.total_collected == 3
    statuses = [item.status for item in report.results]
    assert statuses.count(MutantStatus.TIMED_OUT) == 1
    assert statuses.count(MutantStatus.EXECUTION_ERROR) == 2
    assert report.counts["killed"] == 0
    assert report.counts["survived"] == 0
    assert report.score is None
    assert report.original_preserved
    assert report.workspace_cleaned


def test_run_mutation_validates_requests(tmp_path: Path) -> None:
    write(tmp_path, "calc.py", "def add(a, b):\n    return a + b\n")
    with pytest.raises(ValueError, match="trust-local"):
        run_mutation(LocalBackend(), tmp_path)
    with pytest.raises(ValueError):
        run_mutation(LocalBackend(), tmp_path, max_mutants=0, trusted_local=True)
    with pytest.raises(ValueError):
        run_mutation(LocalBackend(), tmp_path, max_per_file=0, trusted_local=True)
    with pytest.raises(ValueError):
        run_mutation(LocalBackend(), tmp_path, timeout_seconds=0, trusted_local=True)
    for unsafe_path in (
        "../outside.py",
        "/etc/passwd",
        "C:outside.py",
        "calc.py/../other.py",
    ):
        with pytest.raises(ValueError):
            run_mutation(
                LocalBackend(),
                tmp_path,
                files=(unsafe_path,),
                trusted_local=True,
            )
    with pytest.raises(ValueError, match="regular file"):
        run_mutation(
            LocalBackend(),
            tmp_path,
            files=("missing.py",),
            trusted_local=True,
        )
    link = tmp_path / "linked.py"
    try:
        link.symlink_to(tmp_path / "calc.py")
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation is not permitted in this environment")
    with pytest.raises(ValueError, match="regular file"):
        run_mutation(
            LocalBackend(),
            tmp_path,
            files=("linked.py",),
            trusted_local=True,
        )
    with pytest.raises(ValueError):
        run_mutation(
            LocalBackend(), tmp_path, files=("../calc.py",), trusted_local=True
        )
    with pytest.raises(ValueError):
        run_mutation(LocalBackend(), tmp_path, extra_args=("\x00",), trusted_local=True)
