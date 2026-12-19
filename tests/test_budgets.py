"""Behavioral tests for the opt-in bounded analysis API."""

from __future__ import annotations

import json

import pytest

from catch.cli import EXIT_DIAGNOSTICS, main
from catch.config import CatchConfig
from catch.lens.budgets import analyze_repository_bounded


def _repo(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("def f():\n    return 2\n", encoding="utf-8")
    return tmp_path


def test_no_limits_is_complete(tmp_path):
    report = analyze_repository_bounded(_repo(tmp_path), CatchConfig())
    assert report.complete
    assert report.usage.discovered_files == 2
    assert report.usage.analyzed_files == 2
    assert report.usage.ast_nodes > 0
    assert report.analysis.to_dict()["schema_version"] == 1


@pytest.mark.parametrize(
    ("setting", "limit", "exceeded"),
    [
        ("max_discovered_files", 1, "max_discovered_files"),
        ("max_analyzed_files", 1, "max_analyzed_files"),
        ("max_total_bytes", 1, "max_total_bytes"),
        ("max_ast_nodes", 1, "max_ast_nodes"),
    ],
)
def test_global_limits(tmp_path, setting, limit, exceeded):
    report = analyze_repository_bounded(
        _repo(tmp_path), CatchConfig(**{setting: limit})
    )
    assert not report.complete
    assert exceeded in report.exceeded
    assert report.analysis.has_diagnostics


def test_byte_limit_exact_boundary(tmp_path):
    (tmp_path / "a.py").write_bytes(b"x=1\n")
    report = analyze_repository_bounded(tmp_path, CatchConfig(max_total_bytes=4))
    assert report.complete
    assert report.usage.bytes_read == 4


def test_empty_repository(tmp_path):
    report = analyze_repository_bounded(tmp_path, CatchConfig(max_analyzed_files=1))
    assert report.complete
    assert report.usage.analyzed_files == 0


def test_budget_cli_json(tmp_path, capsys):
    _repo(tmp_path)
    code = main(
        ["analyze", str(tmp_path), "--format", "budget", "--max-analyzed-files", "1"]
    )
    output = json.loads(capsys.readouterr().out)
    assert code == EXIT_DIAGNOSTICS
    assert output["complete"] is False
    assert output["usage"]["analyzed_files"] == 1
    assert output["analysis"]["schema_version"] == 1


def test_toml_and_cli_override(tmp_path, capsys):
    _repo(tmp_path)
    (tmp_path / "catch.toml").write_text("max_analyzed_files = 1\n", encoding="utf-8")
    assert (
        main(
            [
                "analyze",
                str(tmp_path),
                "--format",
                "budget",
                "--max-analyzed-files",
                "2",
            ]
        )
        == 0
    )
    output = json.loads(capsys.readouterr().out)
    assert output["complete"] is True
