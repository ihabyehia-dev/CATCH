"""CLI integration tests for Phases 5-11 commands and exit codes."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from catch.report import read_report_file, validate_report
from conftest import write

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_INVALID_PATH = 3
EXIT_DIAGNOSTICS = 4
EXIT_INFRASTRUCTURE = 5

_NO_CACHE = ("--pytest-arg=-p", "--pytest-arg=no:cacheprovider")


def run_cli(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", "-m", "catch", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=cwd,
        check=False,
        timeout=120,
    )


def _passing_project(root: Path) -> None:
    write(
        root,
        "calc.py",
        "def add(a: int, b: int) -> int:\n"
        '    """Add two integers.\n\n'
        "    >>> add(2, 3)\n"
        "    5\n"
        '    """\n'
        "    return a + b\n",
    )
    write(
        root,
        "test_calc.py",
        "from calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n",
    )


def _local_args() -> tuple[str, ...]:
    return ("--backend", "local", "--trust-local", "--python", sys.executable)


def test_help_lists_new_commands() -> None:
    result = run_cli("--help")
    assert result.returncode == EXIT_OK
    for command in ("forge", "sentinel", "mutate", "ai", "verify", "report"):
        assert command in result.stdout


def test_forge_cli_preview_write_collision_validate_and_exit_codes(
    tmp_path: Path,
) -> None:
    _passing_project(tmp_path)
    preview = run_cli("forge", str(tmp_path), "--module", "calc.py", "--format", "json")
    assert preview.returncode == EXIT_OK, preview.stderr
    payload = json.loads(preview.stdout)
    assert payload["written"] == []
    assert payload["validation"] is None
    candidates = payload["modules"][0]["candidates"]
    assert any(candidate["kind"] == "contract" for candidate in candidates)
    assert all(candidate["requires_review"] is True for candidate in candidates)
    destination = tmp_path / "tests/generated/test_calc_generated.py"
    assert not destination.exists()

    invalid = run_cli(
        "forge",
        str(tmp_path),
        "--module",
        "calc.py",
        "--validate",
        "--backend",
        "local",
    )
    assert invalid.returncode == EXIT_USAGE
    assert "--validate requires --write" in invalid.stderr

    no_trust = run_cli(
        "forge",
        str(tmp_path),
        "--module",
        "calc.py",
        "--write",
        "--validate",
        "--backend",
        "local",
    )
    assert no_trust.returncode == EXIT_USAGE
    assert "--trust-local" in no_trust.stderr

    written = run_cli(
        "forge",
        str(tmp_path),
        "--module",
        "calc.py",
        "--write",
        "--validate",
        *_local_args(),
        "--format",
        "json",
    )
    assert written.returncode == EXIT_OK, written.stderr
    written_payload = json.loads(written.stdout)
    assert written_payload["written"] == ["tests/generated/test_calc_generated.py"]
    validation = written_payload["validation"]
    assert validation["report_complete"] is True
    assert validation["counts"]["failed"] == 0
    assert validation["counts"]["passed"] >= 1
    assert destination.is_file()
    original = destination.read_bytes()

    collision = run_cli(
        "forge", str(tmp_path), "--module", "calc.py", "--write", "--format", "json"
    )
    assert collision.returncode == EXIT_DIAGNOSTICS
    assert "already exists" in collision.stderr
    assert destination.read_bytes() == original

    overwritten = run_cli(
        "forge",
        str(tmp_path),
        "--module",
        "calc.py",
        "--write",
        "--overwrite",
        "--format",
        "json",
    )
    assert overwritten.returncode == EXIT_OK, overwritten.stderr
    assert destination.read_bytes() == original

    missing = run_cli("forge", str(tmp_path / "missing"), "--format", "json")
    assert missing.returncode == EXIT_INVALID_PATH
    unsafe = run_cli(
        "forge", str(tmp_path), "--module", "../outside.py", "--format", "json"
    )
    assert unsafe.returncode == EXIT_DIAGNOSTICS


def test_sentinel_cli_reports_json_saves_compares_and_uses_exit_codes(
    tmp_path: Path,
) -> None:
    _passing_project(tmp_path)
    no_trust = run_cli("sentinel", str(tmp_path), "--backend", "local")
    assert no_trust.returncode == EXIT_USAGE
    assert "--trust-local" in no_trust.stderr

    passing = run_cli(
        "sentinel",
        str(tmp_path),
        *_local_args(),
        *_NO_CACHE,
        "--format",
        "json",
        "--save",
        str(tmp_path / "sentinel-good.json"),
    )
    assert passing.returncode == EXIT_OK, passing.stderr
    payload = json.loads(passing.stdout)
    assert payload["schema_version"] == 1
    assert payload["summary"].get("failed", 0) == 0
    assert payload["report_complete"] is True
    saved_diagnostics = json.loads(
        (tmp_path / "sentinel-good.json").read_text(encoding="utf-8")
    )
    assert saved_diagnostics["summary"]["passed"] == 1
    assert saved_diagnostics["groups"] == []
    assert saved_diagnostics["execution"]["outcome"] == "success"

    write(
        tmp_path,
        "test_calc.py",
        "from calc import add\n\ndef test_add():\n    assert add(2, 3) == 6\n",
    )
    failing = run_cli(
        "sentinel",
        str(tmp_path),
        *_local_args(),
        *_NO_CACHE,
        "--format",
        "json",
        "--compare",
        str(tmp_path / "sentinel-good.json"),
    )
    assert failing.returncode == EXIT_DIAGNOSTICS, failing.stderr
    failed_payload = json.loads(failing.stdout)
    assert failed_payload["summary"]["failed"] == 1
    assert failed_payload["items"][0]["category"] == "assertion-failure"
    comparison = failed_payload["comparison"]
    assert len(comparison["new"]) == 1
    assert comparison["resolved"] == []
    assert comparison["improved"] is False

    bad_compare = tmp_path / "bad.json"
    bad_compare.write_text("{not json", encoding="utf-8")
    invalid_compare = run_cli(
        "sentinel",
        str(tmp_path),
        *_local_args(),
        *_NO_CACHE,
        "--format",
        "json",
        "--compare",
        str(bad_compare),
    )
    assert invalid_compare.returncode == EXIT_USAGE
    assert "Traceback" not in invalid_compare.stderr

    missing = run_cli("sentinel", str(tmp_path / "missing"), "--format", "json")
    assert missing.returncode == EXIT_INVALID_PATH


def test_sentinel_cli_text_mode_shows_groups_and_comparison(tmp_path: Path) -> None:
    _passing_project(tmp_path)
    first = run_cli(
        "sentinel",
        str(tmp_path),
        *_local_args(),
        *_NO_CACHE,
        "--save",
        str(tmp_path / "previous.json"),
    )
    assert first.returncode == EXIT_OK
    assert first.stdout.startswith("CATCH Sentinel diagnostics")
    write(
        tmp_path,
        "test_calc.py",
        "from calc import add\n\ndef test_add():\n    raise ValueError('boom')\n",
    )
    second = run_cli(
        "sentinel",
        str(tmp_path),
        *_local_args(),
        *_NO_CACHE,
        "--compare",
        str(tmp_path / "previous.json"),
    )
    assert second.returncode == EXIT_DIAGNOSTICS
    assert "group x1: [runtime-exception]" in second.stdout
    assert "comparison: new=1 resolved=0 persisting=0" in second.stdout
    assert "\x1b" not in second.stdout


def test_mutate_cli_success_baseline_failure_and_exit_codes(tmp_path: Path) -> None:
    _passing_project(tmp_path)
    no_trust = run_cli(
        "mutate", str(tmp_path), "--file", "calc.py", "--backend", "local"
    )
    assert no_trust.returncode == EXIT_USAGE
    assert "--trust-local" in no_trust.stderr

    result = run_cli(
        "mutate",
        str(tmp_path),
        "--file",
        "calc.py",
        "--max-mutants",
        "1",
        "--max-per-file",
        "1",
        *_local_args(),
        *_NO_CACHE,
        "--format",
        "json",
    )
    assert result.returncode == EXIT_OK, result.stderr
    payload = json.loads(result.stdout)
    assert payload["baseline"]["ok"] is True
    assert payload["score"] == 100.0
    assert payload["original_preserved"] is True
    assert payload["workspace_cleaned"] is True
    assert payload["files"] == ["calc.py"]
    assert payload["counts"]["killed"] == 1
    assert payload["results"][0]["status"] == "killed"
    assert payload["results"][0]["id"].startswith("m-")
    assert payload["total_collected"] == 1
    assert "def add" in (tmp_path / "calc.py").read_text(encoding="utf-8")
    assert [
        path.name for path in tmp_path.iterdir() if "mutant" in path.name.lower()
    ] == []

    write(
        tmp_path,
        "test_calc.py",
        "from calc import add\n\ndef test_add():\n    assert add(2, 3) == 6\n",
    )
    failed_baseline = run_cli(
        "mutate",
        str(tmp_path),
        "--file",
        "calc.py",
        "--max-mutants",
        "1",
        *_local_args(),
        *_NO_CACHE,
        "--format",
        "json",
    )
    assert failed_baseline.returncode == EXIT_DIAGNOSTICS
    failed_payload = json.loads(failed_baseline.stdout)
    assert failed_payload["baseline"]["ok"] is False
    assert failed_payload["score"] is None
    assert "baseline" in failed_payload["error"].lower()

    text_mode = run_cli(
        "mutate",
        str(tmp_path),
        "--file",
        "calc.py",
        "--max-mutants",
        "0",
        *_local_args(),
    )
    assert text_mode.returncode == EXIT_USAGE
    assert "budgets must be positive" in text_mode.stderr.lower()

    missing = run_cli("mutate", str(tmp_path / "missing"), *_local_args())
    assert missing.returncode == EXIT_INVALID_PATH


def test_ai_cli_requires_explicit_source_transmission_and_validates_output(
    tmp_path: Path,
) -> None:
    source = write(
        tmp_path,
        "calc.py",
        "PASSWORD = 'contract-secret'\ndef add(a, b):\n    return a + b\n",
    )
    context = write(
        tmp_path,
        "context.json",
        json.dumps({"overall": "failed", "tests": ["test_add"]}),
    )
    without_flag = run_cli(
        "ai",
        "summarize-source",
        "--provider",
        "fake",
        "--source-file",
        str(source),
        "--format",
        "json",
    )
    assert without_flag.returncode == EXIT_DIAGNOSTICS
    assert (
        "transmit" in without_flag.stderr.lower()
        or "allow-source-transmission" in without_flag.stderr
    )

    with_flag = run_cli(
        "ai",
        "summarize-source",
        "--provider",
        "fake",
        "--source-file",
        str(source),
        "--allow-source-transmission",
        "--format",
        "json",
    )
    assert with_flag.returncode == EXIT_OK, with_flag.stderr
    payload = json.loads(with_flag.stdout)
    assert payload["status"] == "unverified-suggestion"
    assert payload["verified"] is False
    assert payload["task"] == "summarize-source"
    assert payload["provider"] == "fake"
    assert payload["warnings"]
    assert payload["content"]["summary"].startswith("Offline fake provider")
    assert "contract-secret" not in with_flag.stdout

    context_task = run_cli(
        "ai",
        "interpret-verification",
        "--provider",
        "fake",
        "--context-file",
        str(context),
    )
    assert context_task.returncode == EXIT_OK, context_task.stderr
    assert "unverified-suggestion (never executed or applied)" in context_task.stdout

    missing_context = run_cli("ai", "explain-failure", "--provider", "fake")
    assert missing_context.returncode == EXIT_DIAGNOSTICS
    assert "requires" in missing_context.stderr

    missing_file = run_cli(
        "ai",
        "explain-failure",
        "--provider",
        "fake",
        "--context-file",
        str(tmp_path / "missing.json"),
    )
    assert missing_file.returncode == EXIT_DIAGNOSTICS

    remote = run_cli(
        "ai",
        "explain-failure",
        "--provider",
        "ollama",
        "--host",
        "http://example.com:11434",
        "--context-file",
        str(context),
    )
    assert remote.returncode == EXIT_DIAGNOSTICS
    assert "allow_remote" in remote.stderr


def test_verify_cli_passes_reports_html_and_ai_without_changing_status(
    tmp_path: Path,
) -> None:
    _passing_project(tmp_path)
    no_trust = run_cli("verify", str(tmp_path), "--backend", "local")
    assert no_trust.returncode == EXIT_USAGE
    assert "--trust-local" in no_trust.stderr

    report_path = tmp_path / "out" / "verify.json"
    html_path = tmp_path / "out" / "verify.html"
    report_path.parent.mkdir()
    result = run_cli(
        "verify",
        str(tmp_path),
        *_local_args(),
        *_NO_CACHE,
        "--coverage",
        "--source",
        "calc.py",
        "--min-coverage",
        "50",
        "--mutation",
        "--mutation-max-mutants",
        "1",
        "--min-mutation-score",
        "100",
        "--ai",
        "--ai-provider",
        "fake",
        "--format",
        "json",
        "--report",
        str(report_path),
        "--html",
        str(html_path),
    )
    assert result.returncode == EXIT_OK, result.stderr
    payload = json.loads(result.stdout)
    assert payload["overall"] == "passed"
    assert payload["complete"] is True
    stages = {stage["name"]: stage for stage in payload["stages"]}
    assert stages["coverage"]["data"]["percent"] >= 50.0
    assert stages["mutation"]["data"]["score"] == 100.0
    assert stages["ai"]["data"]["status"] == "unverified-suggestion"
    gates = {gate["name"]: gate for gate in payload["gates"]}
    assert gates["coverage"]["passed"] is True
    assert gates["mutation-score"]["passed"] is True
    assert gates["completion"]["passed"] is True
    saved = read_report_file(report_path)
    assert validate_report(saved) == payload
    html_text = html_path.read_text(encoding="utf-8")
    assert html_text.startswith("<!DOCTYPE html>")
    assert "Overall: passed" in html_text
    assert "<script" not in html_text.lower()

    report_cli = run_cli("report", str(report_path), "--format", "html")
    assert report_cli.returncode == EXIT_OK
    assert report_cli.stdout.startswith("<!DOCTYPE html>")
    assert "CATCH verification report" in report_cli.stdout
    text_cli = run_cli("report", str(report_path))
    assert text_cli.returncode == EXIT_OK
    assert text_cli.stdout.startswith("CATCH verification report")
    json_cli = run_cli("report", str(report_path), "--format", "json")
    assert json_cli.returncode == EXIT_OK
    assert json.loads(json_cli.stdout)["overall"] == "passed"
    output_path = tmp_path / "rendered.txt"
    rendered = run_cli("report", str(report_path), "--output", str(output_path))
    assert rendered.returncode == EXIT_OK
    assert rendered.stdout == ""
    assert "overall: passed" in output_path.read_text(encoding="utf-8")

    invalid_report = run_cli("report", str(tmp_path / "missing.json"))
    assert invalid_report.returncode == EXIT_USAGE
    assert "Traceback" not in invalid_report.stderr


def test_verify_cli_returns_diagnostics_and_infrastructure_exit_codes(
    tmp_path: Path,
) -> None:
    _passing_project(tmp_path)
    write(
        tmp_path,
        "test_calc.py",
        "from calc import add\n\ndef test_add():\n    assert add(2, 3) == 6\n",
    )
    failing = run_cli(
        "verify",
        str(tmp_path),
        *_local_args(),
        *_NO_CACHE,
        "--format",
        "json",
    )
    assert failing.returncode == EXIT_DIAGNOSTICS
    failing_payload = json.loads(failing.stdout)
    assert failing_payload["overall"] == "failed"

    selection_infra = run_cli(
        "verify",
        str(tmp_path),
        *_local_args(),
        *_NO_CACHE,
        "--selection",
        "--no-execution",
        "--format",
        "json",
    )
    assert selection_infra.returncode == EXIT_INFRASTRUCTURE
    infra_payload = json.loads(selection_infra.stdout)
    assert infra_payload["overall"] == "infrastructure-error"
    selection_stage = next(
        stage for stage in infra_payload["stages"] if stage["name"] == "selection"
    )
    assert selection_stage["status"] == "infrastructure-error"

    invalid_path = run_cli("verify", str(tmp_path / "missing"), "--no-execution")
    assert invalid_path.returncode == EXIT_INVALID_PATH

    bad_coverage_source = run_cli(
        "verify",
        str(tmp_path),
        *_local_args(),
        *_NO_CACHE,
        "--coverage",
        "--source",
        "../outside",
    )
    assert bad_coverage_source.returncode == EXIT_USAGE
    bad_gate = run_cli(
        "verify",
        str(tmp_path),
        *_local_args(),
        *_NO_CACHE,
        "--min-coverage",
        "101",
        "--coverage",
    )
    assert bad_gate.returncode == EXIT_USAGE
    bad_generated = run_cli(
        "verify",
        str(tmp_path),
        *_local_args(),
        *_NO_CACHE,
        "--generated-test",
        "../escape.py",
    )
    assert bad_generated.returncode == EXIT_USAGE
    bad_report_path = run_cli(
        "verify",
        str(tmp_path),
        *_local_args(),
        *_NO_CACHE,
        "--report",
        str(tmp_path / "missing-dir" / "report.json"),
    )
    assert bad_report_path.returncode == EXIT_USAGE
