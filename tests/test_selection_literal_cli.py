"""Opt-in CLI integration; no implicit downgrade of safety gates."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from catch.cli import main
from catch.selection.pytest_pure import PytestPureResult


def test_literal_mode_requires_local_trust(tmp_path: Path) -> None:
    assert main(["select-run", str(tmp_path), "--literal-audit"]) == 2
    assert (
        main(["select-run", str(tmp_path), "--literal-audit", "--backend", "local"])
        == 2
    )
    assert main(["select-run", str(tmp_path), "--literal-audit", "--trust-local"]) == 2


def test_literal_mode_passes_selection_to_real_pytest(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    result = PytestPureResult(
        "optimized", ("tests/test_a.py",), ("tests/test_b.py",), 0, "1 passed", "", ()
    )
    with patch(
        "catch.selection.pytest_pure.run_pure_pytest", return_value=result
    ) as runner:
        code = main(
            [
                "select-run",
                str(tmp_path),
                "--literal-audit",
                "--backend",
                "local",
                "--trust-local",
                "--timeout",
                "12",
            ]
        )
    assert code == 0
    assert runner.call_args.kwargs["timeout"] == 12
    data = json.loads(capsys.readouterr().out)
    assert data["phase3_pipeline"] is True
    assert data["audit"]["excluded"] == ["tests/test_b.py"]


def test_literal_mode_rejection_is_nonzero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    result = PytestPureResult("fallback", (), (), None, "", "", ("unknown source",))
    with patch("catch.selection.pytest_pure.run_pure_pytest", return_value=result):
        code = main(
            [
                "select-run",
                str(tmp_path),
                "--literal-audit",
                "--backend",
                "local",
                "--trust-local",
            ]
        )
    assert code == 4
    assert json.loads(capsys.readouterr().out)["audit"]["status"] == "fallback"


def test_literal_full_mode_disables_optimization(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    result = PytestPureResult("full", ("tests/test_a.py",), (), 0, "1 passed", "", ())
    with patch(
        "catch.selection.pytest_pure.run_pure_pytest", return_value=result
    ) as runner:
        code = main(
            [
                "select-run",
                str(tmp_path),
                "--literal-audit",
                "--backend",
                "local",
                "--trust-local",
                "--mode",
                "full",
            ]
        )
    assert code == 0
    assert runner.call_args.kwargs["optimized"] is False
    assert json.loads(capsys.readouterr().out)["audit"]["status"] == "full"
