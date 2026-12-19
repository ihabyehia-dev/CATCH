"""Regression coverage for static Phase 2B metrics."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from catch.cli import EXIT_DIAGNOSTICS, EXIT_OK, main
from catch.lens import analyze_control_flow, analyze_repository_control_flow


def test_branches_and_complexity_are_deterministic() -> None:
    source = """
def check(x, y):
    if x and y:
        return 1
    elif x:
        return 2
    else:
        return 3
"""
    result = analyze_control_flow(source, threshold=3)
    assert result == analyze_control_flow(source, threshold=3)
    assert result.functions[0].complexity == 4
    assert result.functions[0].exceeds_threshold
    assert {"if", "boolean", "else"} <= {f.kind for f in result.facts}
    assert all(f.owner == "check" for f in result.facts)


def test_exception_facts_and_match() -> None:
    source = """
def f(x):
    try:
        match x:
            case 1:
                raise ValueError()
            case n if n > 2:
                pass
    except:
        raise
    finally:
        pass
"""
    result = analyze_control_flow(source)
    assert result.functions[0].complexity == 4
    assert any(f.kind == "except" and f.detail == "bare" for f in result.facts)
    assert any(f.kind == "raise" and f.detail == "reraise" for f in result.facts)
    assert any(f.kind == "finally" for f in result.facts)
    assert any(f.kind == "case" and f.detail == "guarded" for f in result.facts)


def test_nested_functions_and_async_ownership() -> None:
    source = """
async def outer(x):
    def inner(y):
        return 1 if y else 2
    if x:
        return await inner(x)
"""
    result = analyze_control_flow(source)
    assert [(f.qualified_name, f.complexity, f.is_async) for f in result.functions] == [
        ("outer", 2, True),
        ("outer.inner", 2, False),
    ]
    assert result.module_complexity == 1


def test_comprehensions_and_boolean_decisions() -> None:
    result = analyze_control_flow(
        "def f(xs):\n    return [x for x in xs if x and x > 2]\n"
    )
    assert result.functions[0].complexity == 4


def test_invalid_source_and_threshold() -> None:
    with pytest.raises(SyntaxError):
        analyze_control_flow("def f(: pass")
    with pytest.raises(ValueError):
        analyze_control_flow("pass", threshold=0)


def test_repository_and_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "good.py").write_text("def f(x):\n    return 1 if x else 2\n")
    (tmp_path / "bad.py").write_text("def broken(:\n")
    report = analyze_repository_control_flow(tmp_path, threshold=1)
    assert len(report.files) == 2
    assert report.files[0].analysis is None
    assert report.files[1].analysis is not None
    assert report.files[1].analysis.functions[0].exceeds_threshold
    assert main(["metrics", str(tmp_path), "--threshold", "1"]) == EXIT_DIAGNOSTICS
    output = json.loads(capsys.readouterr().out)
    assert output["threshold"] == 1
    assert output["schema_version"] == 1
    (tmp_path / "bad.py").unlink()
    assert main(["metrics", str(tmp_path)]) == EXIT_OK
