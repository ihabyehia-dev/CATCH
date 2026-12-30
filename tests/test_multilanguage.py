"""CATCH V4 adapters: no network, no Docker, no host execution without trust."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from catch.runtime.backends.local import LocalBackend
from catch.runtime.enums import ExecutionOutcome
from catch.runtime.models import ExecutionResult
from catch.testing.multilanguage import (
    _decode_js,
    _parse_go_json,
    _parse_js_json,
    detect_frameworks,
    run_framework,
)


class StubBackend:
    name = "stub"

    def __init__(self, execution: ExecutionResult):
        self.execution = execution
        self.requests = []

    def is_available(self) -> bool:
        return True

    def execute(self, request):
        self.requests.append(request)
        return self.execution


def javascript_report(*, status: str = "passed") -> dict:
    return {
        "numTotalTests": 1,
        "testResults": [
            {
                "name": "/workspace/example.test.js",
                "assertionResults": [
                    {
                        "fullName": "adds correctly",
                        "status": status,
                        "duration": 12,
                        "failureMessages": ["expected 2 but received 3"]
                        if status == "failed"
                        else [],
                    }
                ],
            }
        ],
    }


def test_detects_declared_frameworks_without_execution(tmp_path: Path):
    (tmp_path / "package.json").write_text(
        json.dumps({"devDependencies": {"vitest": "*", "jest": "*"}})
    )
    (tmp_path / "go.mod").write_text("module example.test/foo\n")
    (tmp_path / "Cargo.toml").write_text("[package]\nname='foo'\n")
    result = {item.framework: item for item in detect_frameworks(tmp_path)}
    assert set(result) == {"vitest", "jest", "go", "cargo"}
    assert result["cargo"].runnable is False
    assert result["vitest"].runnable


def test_invalid_json_does_not_guess_jest(tmp_path: Path):
    (tmp_path / "package.json").write_text("not-json")
    assert detect_frameworks(tmp_path) == ()


def test_js_report_parses_real_jest_shape():
    cases = _parse_js_json(javascript_report(status="failed"))
    assert len(cases) == 1
    assert cases[0].nodeid == "example.test.js::adds correctly"
    assert cases[0].outcome == "failed"
    assert cases[0].duration_seconds == 0.012
    assert "expected 2" in cases[0].message


def test_js_rejects_inconsistent_counts():
    report = javascript_report()
    report["numTotalTests"] = 99
    with pytest.raises(ValueError):
        _parse_js_json(report)


def test_go_events_parse_success_and_failure():
    data = [
        {"Action": "run", "Package": "example/x", "Test": "TestA"},
        {"Action": "pass", "Package": "example/x", "Test": "TestA", "Elapsed": 0.1},
        {"Action": "run", "Package": "example/x", "Test": "TestB"},
        {"Action": "fail", "Package": "example/x", "Test": "TestB", "Elapsed": 0.2},
        {"Action": "fail", "Package": "example/x"},
    ]
    cases = _parse_go_json("\n".join(json.dumps(item) for item in data))
    assert [c.outcome for c in cases] == ["passed", "failed"]


def test_go_rejects_unfinished_run():
    with pytest.raises(ValueError):
        _parse_go_json('{"Action":"run","Package":"x","Test":"TestX"}\n')


def test_run_js_with_structured_report_and_backend(tmp_path: Path):
    (tmp_path / "package.json").write_text('{"devDependencies":{"jest":"30.0.5"}}')
    envelope = {
        "schema_version": 1,
        "exit_code": 1,
        "report": javascript_report(status="failed"),
    }
    stdout = (
        "\nCATCH_FRAMEWORK_REPORT_START_V1\n"
        + json.dumps(envelope)
        + "\nCATCH_FRAMEWORK_REPORT_END_V1\n"
    )
    backend = StubBackend(
        ExecutionResult(
            outcome=ExecutionOutcome.FAILED, exit_code=1, stdout=stdout, backend="stub"
        )
    )
    result = run_framework(backend, tmp_path, "jest")
    assert result.report_complete is True
    assert result.counts["failed"] == 1
    assert backend.requests[0].argv[:2] == ("node", "-e")
    assert backend.requests[0].trusted_local is False


def test_js_fail_closed_on_missing_report(tmp_path: Path):
    (tmp_path / "package.json").write_text('{"devDependencies":{"vitest":"3.2.4"}}')
    backend = StubBackend(
        ExecutionResult(
            outcome=ExecutionOutcome.FAILED,
            exit_code=7,
            stderr="CATCH_FRAMEWORK_TOOLCHAIN_MISSING",
            backend="stub",
        )
    )
    result = run_framework(backend, tmp_path, "vitest")
    assert not result.report_complete
    assert result.counts["passed"] == 0
    assert "not installed" in result.error


def test_js_fail_closed_on_truncation(tmp_path: Path):
    (tmp_path / "package.json").write_text('{"devDependencies":{"jest":"30"}}')
    backend = StubBackend(
        ExecutionResult(
            outcome=ExecutionOutcome.FAILED, exit_code=1, output_truncated=True
        )
    )
    result = run_framework(backend, tmp_path, "jest")
    assert not result.report_complete
    assert "truncated" in result.error


def test_rejects_unsupported_or_unannounced_framework(tmp_path: Path):
    with pytest.raises(ValueError):
        run_framework(
            StubBackend(ExecutionResult(ExecutionOutcome.SUCCESS)), tmp_path, "cargo"
        )
    with pytest.raises(ValueError):
        run_framework(
            StubBackend(ExecutionResult(ExecutionOutcome.SUCCESS)), tmp_path, "jest"
        )


def test_local_requires_trust(tmp_path: Path):
    (tmp_path / "go.mod").write_text("module example.com/test\n")
    result = run_framework(LocalBackend(), tmp_path, "go", trusted_local=False)
    assert not result.report_complete
    assert result.execution.outcome == ExecutionOutcome.POLICY_VIOLATION


@pytest.mark.skipif(shutil.which("go") is None, reason="Go toolchain unavailable")
def test_real_go_execution_using_explicit_trusted_local_fixture(tmp_path: Path):
    (tmp_path / "go.mod").write_text("module example.com/small\n\ngo 1.23\n")
    (tmp_path / "small_test.go").write_text(
        'package small\nimport "testing"\nfunc TestPass(t *testing.T) {}\n'
    )
    result = run_framework(LocalBackend(), tmp_path, "go", trusted_local=True)
    assert result.report_complete, (result.error, result.execution.stderr[-500:])
    assert result.counts["passed"] == 1


def test_go_package_failure_without_test_is_an_error():
    events = [
        {"Action": "pass", "Package": "example/x", "Test": "TestA", "Elapsed": 0.1},
        {"Action": "fail", "Package": "example/x"},
    ]
    cases = _parse_go_json("\n".join(json.dumps(item) for item in events))
    assert any(c.outcome == "error" and c.nodeid == "package:example/x" for c in cases)


def test_bad_envelope_is_incomplete():
    assert (
        _decode_js(
            "\nCATCH_FRAMEWORK_REPORT_START_V1\n{}\nCATCH_FRAMEWORK_REPORT_END_V1\n"
        )
        is None
    )


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js unavailable")
def test_real_node_transport_with_simulated_jest_cli(tmp_path: Path):
    """Exercise the actual Node bridge with a stub CLI, NOT genuine Jest."""
    (tmp_path / "package.json").write_text('{"devDependencies":{"jest":"30"}}')
    cli = tmp_path / "node_modules" / "jest" / "bin" / "jest.js"
    cli.parent.mkdir(parents=True)
    cli.write_text(
        "const fs = require('node:fs');\n"
        "const output = process.argv.find(s => s.startsWith('--outputFile='));\n"
        "if (!output) process.exit(2);\n"
        "fs.writeFileSync(output.substring(13), JSON.stringify({\n"
        "numTotalTests:1, testResults:[{name:'/workspace/demo.test.js',\n"
        "assertionResults:[{fullName:'runs',status:'passed',duration:4,failureMessages:[]}]}]}));\n"
    )
    result = run_framework(LocalBackend(), tmp_path, "jest", trusted_local=True)
    assert result.report_complete, (result.error, result.execution.stderr)
    assert result.counts["passed"] == 1


def test_approved_image_names_only():
    from catch.runtime.backends.docker import DockerBackend

    assert DockerBackend("catch-node:22").image == "catch-node:22"
    assert DockerBackend("catch-go:1.25").image == "catch-go:1.25"
    with pytest.raises(ValueError, match="allowlisted"):
        DockerBackend("node:latest")
