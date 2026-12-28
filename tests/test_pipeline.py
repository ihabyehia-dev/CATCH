"""Pipeline integration and CLI safety regression tests."""

import json
import sys
from pathlib import Path

import pytest

from catch.cli import main
from catch.pipeline import run_pipeline
from catch.runtime.backends.local import LocalBackend


def _project(root: Path, *, passing: bool = True) -> None:
    (root / "app.py").write_text("def add(a, b):\n    return a + b\n")
    assertion = "== 3" if passing else "== 4"
    (root / "test_app.py").write_text(
        "from app import add\ndef test_add():\n    assert add(1, 2) " + assertion + "\n"
    )


def test_success(tmp_path: Path) -> None:
    _project(tmp_path)
    result = run_pipeline(
        LocalBackend(),
        tmp_path,
        source="app.py",
        trusted_local=True,
        python_executable=sys.executable,
        args=("-q",),
    )
    assert result.complete, result.to_dict()["errors"]
    assert result.tests_passed is True
    assert result.coverage is not None
    assert result.coverage.percent is not None
    assert json.loads(json.dumps(result.to_dict(), sort_keys=True)) == result.to_dict()


def test_failure_preserves_coverage(tmp_path: Path) -> None:
    _project(tmp_path, passing=False)
    result = run_pipeline(
        LocalBackend(),
        tmp_path,
        source="app.py",
        trusted_local=True,
        python_executable=sys.executable,
        args=("-q",),
    )
    assert result.complete
    assert result.tests_passed is False
    assert result.coverage is not None
    assert result.coverage.report_complete


def test_requires_trust(tmp_path: Path) -> None:
    _project(tmp_path)
    with pytest.raises(ValueError, match="trust"):
        run_pipeline(LocalBackend(), tmp_path)


def test_cli_rejects_unsafe_local(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _project(tmp_path)
    assert main(["run", str(tmp_path), "--backend", "local"]) == 2
    assert "--trust-local" in capsys.readouterr().err


def test_cli_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _project(tmp_path)
    code = main(
        [
            "run",
            str(tmp_path),
            "--backend",
            "local",
            "--trust-local",
            "--python",
            sys.executable,
            "--source",
            "app.py",
            "--pytest-arg=-q",
        ]
    )
    assert code == 0
    report = json.loads(capsys.readouterr().out)
    assert report["schema_version"] == 1
    assert report["tests_passed"] is True


def test_default_source_measures_production_only(tmp_path: Path) -> None:
    _project(tmp_path)
    result = run_pipeline(
        LocalBackend(),
        tmp_path,
        trusted_local=True,
        python_executable=sys.executable,
        args=("-q",),
    )
    assert result.complete, result.to_dict()["errors"]
    assert result.coverage is not None
    assert result.coverage.sources == ("app.py",)
    assert [item.path for item in result.coverage.files] == ["app.py"]
    assert result.coverage.percent == pytest.approx(100.0)


def test_cli_run_and_verify_default_to_production_scope(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _project(tmp_path)
    run_code = main(
        [
            "run",
            str(tmp_path),
            "--backend",
            "local",
            "--trust-local",
            "--python",
            sys.executable,
            "--pytest-arg=-q",
        ]
    )
    assert run_code == 0, capsys.readouterr().err
    run_payload = json.loads(capsys.readouterr().out)
    assert run_payload["coverage"]["sources"] == ["app.py"]
    assert [item["path"] for item in run_payload["coverage"]["files"]] == ["app.py"]

    verify_code = main(
        [
            "verify",
            str(tmp_path),
            "--backend",
            "local",
            "--trust-local",
            "--python",
            sys.executable,
            "--coverage",
            "--pytest-arg=-q",
            "--format",
            "json",
        ]
    )
    assert verify_code == 0, capsys.readouterr().err
    verify_payload = json.loads(capsys.readouterr().out)
    stages = {stage["name"]: stage for stage in verify_payload["stages"]}
    coverage_stage = stages["coverage"]
    assert coverage_stage["status"] == "passed"
    assert coverage_stage["data"]["sources"] == ["app.py"]
    assert [item["path"] for item in coverage_stage["data"]["files"]] == ["app.py"]


def test_partial_report_on_missing_dependency(tmp_path: Path) -> None:
    from catch.runtime.enums import ExecutionOutcome
    from catch.runtime.models import ExecutionResult

    _project(tmp_path)

    class MissingBackend:
        name = "mock"

        def execute(self, request: object) -> ExecutionResult:
            return ExecutionResult(
                outcome=ExecutionOutcome.FAILED,
                exit_code=5,
                stderr="CATCH_SCOPE_MISSING_COVERAGE",
            )

    result = run_pipeline(MissingBackend(), tmp_path)  # type: ignore[arg-type]
    assert result.analysis is not None
    assert result.coverage is not None
    assert not result.complete
    assert result.tests_passed is None
    assert "not installed" in result.coverage_error
