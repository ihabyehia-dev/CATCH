import json
import os
import sys
from pathlib import Path

import pytest

from catch.runtime.backends.local import LocalBackend
from catch.runtime.enums import ExecutionOutcome
from catch.runtime.models import ExecutionResult
from catch.scope.coverage import _decode, run_coverage


def test_scope_local(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text(
        "def f(x):\n    if x:\n        return 1\n    return 0\n"
    )
    (tmp_path / "test_app.py").write_text(
        "from app import f\ndef test_f(): assert f(True) == 1\n"
    )
    result = run_coverage(
        LocalBackend(),
        tmp_path,
        trusted_local=True,
        python_executable=sys.executable,
        source="app.py",
        args=("-q",),
    )
    assert result.report_complete, (result.error, result.execution.stderr)
    assert result.execution.outcome == ExecutionOutcome.SUCCESS
    assert any(f.path == "app.py" for f in result.files)
    assert 0 < result.percent < 100
    assert result.to_dict()["tests"][0]["outcome"] == "passed"


def test_scope_failing_tests_still_report(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("x = 1\n")
    (tmp_path / "test_app.py").write_text("import app\ndef test_fail(): assert False\n")
    result = run_coverage(
        LocalBackend(),
        tmp_path,
        trusted_local=True,
        python_executable=sys.executable,
        source="app.py",
        args=("-q",),
    )
    assert result.report_complete, (result.error, result.execution.stderr)
    assert result.execution.outcome == ExecutionOutcome.FAILED
    assert result.percent == 100


def test_scope_untrusted_local(tmp_path: Path) -> None:
    result = run_coverage(LocalBackend(), tmp_path, python_executable=sys.executable)
    assert not result.report_complete
    assert result.execution.outcome == ExecutionOutcome.POLICY_VIOLATION


@pytest.mark.parametrize("source", ["../outside", "/etc", "C:/outside", ""])
def test_scope_rejects_source(source: str, tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        run_coverage(LocalBackend(), tmp_path, source=source)


def test_scope_bad_reports() -> None:
    assert _decode("") is None
    assert _decode("\nCATCH_SCOPE_START_V1\n{}\nCATCH_SCOPE_END_V1") is None
    payload = {
        "schema_version": 1,
        "exit_code": 0,
        "files": [{"path": "../bad.py", "executable_lines": [1], "missing_lines": []}],
        "tests": [],
    }
    assert (
        _decode(
            "\nCATCH_SCOPE_START_V1\n" + json.dumps(payload) + "\nCATCH_SCOPE_END_V1"
        )
        is None
    )


def test_scope_missing_dependency(tmp_path: Path) -> None:
    class Backend:
        name = "mock"

        def execute(self, request):
            return ExecutionResult(
                outcome=ExecutionOutcome.FAILED,
                exit_code=5,
                stderr="CATCH_SCOPE_MISSING_COVERAGE",
            )

    result = run_coverage(Backend(), tmp_path)
    assert not result.report_complete
    assert "coverage.py" in result.error


def test_scope_truncated(tmp_path: Path) -> None:
    class Backend:
        name = "mock"

        def execute(self, request):
            return ExecutionResult(
                outcome=ExecutionOutcome.SUCCESS, exit_code=0, output_truncated=True
            )

    assert not run_coverage(Backend(), tmp_path).report_complete


def _write_partial_calc(path: Path) -> None:
    path.write_text(
        "def covered(x: int) -> int:\n"
        "    return x + 1\n"
        "\n"
        "def uncovered(x: int) -> int:\n"
        "    if x > 0:\n"
        "        return x\n"
        "    return -x\n",
        encoding="utf-8",
    )


def test_scope_default_src_layout_measures_only_production(tmp_path: Path) -> None:
    package = tmp_path / "src" / "pkg"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    _write_partial_calc(package / "calc.py")
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_calc.py").write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))\n"
        "from pkg.calc import covered\n"
        "\n"
        "def test_covered() -> None:\n"
        "    assert covered(1) == 2\n"
        "    assert covered(2) == 3\n",
        encoding="utf-8",
    )

    result = run_coverage(
        LocalBackend(),
        tmp_path,
        trusted_local=True,
        python_executable=sys.executable,
        args=("-q",),
    )

    assert result.report_complete, (result.error, result.execution.stderr)
    assert result.sources == ("src",)
    paths = {item.path for item in result.files}
    assert "src/pkg/calc.py" in paths
    assert all(path.startswith("src/") for path in paths)
    assert not any("test_" in path for path in paths)
    calc = next(item for item in result.files if item.path == "src/pkg/calc.py")
    expected = 100.0 * len(calc.covered_lines) / len(calc.executable_lines)
    assert result.percent == pytest.approx(expected)
    assert result.percent < 60.0
    assert result.to_dict()["sources"] == ["src"]


def test_scope_default_flat_package_layout_measures_only_production(
    tmp_path: Path,
) -> None:
    package = tmp_path / "pkg"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    _write_partial_calc(package / "calc.py")
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_calc.py").write_text(
        "from pkg.calc import covered\n"
        "\n"
        "def test_covered() -> None:\n"
        "    assert covered(1) == 2\n",
        encoding="utf-8",
    )

    result = run_coverage(
        LocalBackend(),
        tmp_path,
        trusted_local=True,
        python_executable=sys.executable,
        args=("-q",),
    )

    assert result.report_complete, (result.error, result.execution.stderr)
    assert result.sources == ("pkg",)
    paths = {item.path for item in result.files}
    assert "pkg/calc.py" in paths
    assert all(path.startswith("pkg/") for path in paths)
    assert not any("test_" in path for path in paths)
    assert result.percent is not None
    assert result.percent < 60.0


def test_scope_default_flat_module_layout_excludes_test_files_and_honors_override(
    tmp_path: Path,
) -> None:
    _write_partial_calc(tmp_path / "calc.py")
    (tmp_path / "test_calc.py").write_text(
        "from calc import covered\n"
        "\n"
        "def test_covered() -> None:\n"
        "    assert covered(1) == 2\n"
        "    assert covered(2) == 3\n"
        "    assert covered(3) == 4\n"
        "    assert covered(4) == 5\n"
        "    assert covered(5) == 6\n",
        encoding="utf-8",
    )

    default = run_coverage(
        LocalBackend(),
        tmp_path,
        trusted_local=True,
        python_executable=sys.executable,
        args=("-q",),
    )

    assert default.report_complete, (default.error, default.execution.stderr)
    assert default.sources == ("calc.py",)
    default_paths = {item.path for item in default.files}
    assert default_paths == {"calc.py"}
    assert default.percent is not None
    assert default.percent < 60.0

    explicit = run_coverage(
        LocalBackend(),
        tmp_path,
        trusted_local=True,
        python_executable=sys.executable,
        source=".",
        args=("-q",),
    )

    assert explicit.report_complete, (explicit.error, explicit.execution.stderr)
    assert explicit.sources == (".",)
    explicit_paths = {item.path for item in explicit.files}
    assert "calc.py" in explicit_paths
    assert "test_calc.py" in explicit_paths
    assert explicit.percent is not None
    assert default.percent is not None
    assert explicit.percent > default.percent


def test_scope_explicit_file_source_normalizes_prefix(tmp_path: Path) -> None:
    _write_partial_calc(tmp_path / "calc.py")
    (tmp_path / "test_calc.py").write_text(
        "from calc import covered\n"
        "def test_covered() -> None:\n"
        "    assert covered(1) == 2\n",
        encoding="utf-8",
    )

    result = run_coverage(
        LocalBackend(),
        tmp_path,
        trusted_local=True,
        python_executable=sys.executable,
        source="./calc.py",
        args=("-q",),
    )

    assert result.report_complete, (result.error, result.execution.stderr)
    assert [item.path for item in result.files] == ["calc.py"]


def test_scope_default_without_production_sources_does_not_invent_coverage(
    tmp_path: Path,
) -> None:
    (tmp_path / "test_only.py").write_text(
        "def test_ok() -> None:\n    assert True\n", encoding="utf-8"
    )

    result = run_coverage(
        LocalBackend(),
        tmp_path,
        trusted_local=True,
        python_executable=sys.executable,
        args=("-q",),
    )

    assert result.report_complete, (result.error, result.execution.stderr)
    assert result.sources == ()
    assert result.files == ()
    assert result.percent is None
    assert result.tests[0]["outcome"] == "passed"


def test_scope_default_src_layout_includes_top_level_production_modules(
    tmp_path: Path,
) -> None:
    package = tmp_path / "src" / "pkg"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    _write_partial_calc(package / "calc.py")
    _write_partial_calc(tmp_path / "helper.py")
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_all.py").write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "sys.path.insert(0, str(Path(__file__).resolve().parents[1]))\n"
        "sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))\n"
        "from helper import covered as helper_covered\n"
        "from pkg.calc import covered\n"
        "\n"
        "def test_production() -> None:\n"
        "    assert covered(1) == 2\n"
        "    assert helper_covered(2) == 3\n",
        encoding="utf-8",
    )

    result = run_coverage(
        LocalBackend(),
        tmp_path,
        trusted_local=True,
        python_executable=sys.executable,
        args=("-q",),
    )

    assert result.report_complete, (result.error, result.execution.stderr)
    assert result.sources == ("src", "helper.py")
    paths = {item.path for item in result.files}
    assert {"src/pkg/calc.py", "helper.py"} <= paths
    assert all(path.startswith(("src/", "helper.py")) for path in paths)
    assert not any("test_" in path for path in paths)


def test_scope_default_ignores_linked_production_roots(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "calc.py").write_text("x = 1\n", encoding="utf-8")
    project = tmp_path / "project"
    project.mkdir()
    (project / "test_only.py").write_text(
        "def test_ok() -> None:\n    assert True\n", encoding="utf-8"
    )
    link = project / "pkg"
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(outside), str(link))
    else:
        link.symlink_to(outside, target_is_directory=True)

    try:
        result = run_coverage(
            LocalBackend(),
            project,
            trusted_local=True,
            python_executable=sys.executable,
            args=("-q",),
        )
    finally:
        if os.name == "nt":
            link.rmdir()
        else:
            link.unlink()

    assert result.report_complete, (result.error, result.execution.stderr)
    assert result.sources == ()
    assert result.files == ()


def test_scope_bounded_discovery_failure_is_not_reported_complete(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from catch.scope import coverage

    package = tmp_path / "pkg"
    package.mkdir()
    (package / "a.txt").write_text("not production", encoding="utf-8")
    (package / "b.py").write_text("x = 1\n", encoding="utf-8")
    monkeypatch.setattr(coverage, "_AUTO_SCAN_ENTRY_LIMIT", 1)

    class Backend:
        name = "mock"

        def execute(self, request):  # pragma: no cover - must not run
            raise AssertionError("backend executed with incomplete discovery")

    result = run_coverage(Backend(), tmp_path)
    assert not result.report_complete
    assert "incomplete" in result.error.lower()
    assert result.execution.outcome == ExecutionOutcome.INFRASTRUCTURE_FAILURE
    assert result.execution.exit_code is None


def test_scope_missing_root_is_not_reported_complete(tmp_path: Path) -> None:
    class Backend:
        name = "mock"

        def execute(self, request):  # pragma: no cover - must not run
            raise AssertionError("backend executed for missing root")

    result = run_coverage(Backend(), tmp_path / "missing")
    assert not result.report_complete
    assert result.error


def test_scope_reports_xfail_and_nonstrict_xpass(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("def value():\n    return 1\n", encoding="utf-8")
    (tmp_path / "test_outcomes.py").write_text(
        "import pytest\n"
        "from app import value\n"
        "@pytest.mark.xfail(reason='expected failure')\n"
        "def test_xfail(): assert value() == 2\n"
        "@pytest.mark.xfail(reason='unexpected pass')\n"
        "def test_xpass(): assert value() == 1\n"
        "def test_pass(): assert value() == 1\n",
        encoding="utf-8",
    )

    result = run_coverage(
        LocalBackend(),
        tmp_path,
        trusted_local=True,
        python_executable=sys.executable,
        source="app.py",
        args=("-q",),
    )

    assert result.report_complete, (result.error, result.execution.stderr)
    assert result.execution.outcome == ExecutionOutcome.SUCCESS
    assert result.execution.exit_code == 0
    outcomes = {test["nodeid"]: test["outcome"] for test in result.tests}
    assert outcomes == {
        "test_outcomes.py::test_xfail": "xfail",
        "test_outcomes.py::test_xpass": "xpass",
        "test_outcomes.py::test_pass": "passed",
    }
    assert result.to_dict()["tests"] == list(result.tests)


def test_scope_reports_strict_xpass_as_failure(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "test_strict.py").write_text(
        "import pytest\n"
        "@pytest.mark.xfail(strict=True, reason='must fail')\n"
        "def test_strict_xpass(): assert True\n",
        encoding="utf-8",
    )

    result = run_coverage(
        LocalBackend(),
        tmp_path,
        trusted_local=True,
        python_executable=sys.executable,
        source="app.py",
        args=("-q",),
    )

    assert result.report_complete, (result.error, result.execution.stderr)
    assert result.execution.outcome == ExecutionOutcome.FAILED
    assert result.execution.exit_code == 1
    outcomes = {test["nodeid"]: test["outcome"] for test in result.tests}
    assert outcomes == {"test_strict.py::test_strict_xpass": "failed"}


def test_scope_decode_accepts_six_outcomes_with_replacement_noise() -> None:
    payload = {
        "schema_version": 1,
        "exit_code": 0,
        "files": [
            {
                "path": "app.py",
                "executable_lines": [1, 2],
                "missing_lines": [2],
            }
        ],
        "tests": [
            {
                "nodeid": f"test_a.py::test_{outcome}",
                "outcome": outcome,
                "duration_seconds": 0.01,
                "message": "ok",
            }
            for outcome in (
                "passed",
                "failed",
                "skipped",
                "error",
                "xfail",
                "xpass",
            )
        ],
        "test_files": {"test_a.py::test_xfail": ["app.py"]},
    }
    stdout = (
        "noise \ufffd before\r\n"
        + "CATCH_SCOPE_START_V1\r\n"
        + json.dumps(payload, ensure_ascii=True, separators=(",", ":"))
        + "\r\nCATCH_SCOPE_END_V1\r\n"
        + "noise \ufffd after"
    )

    decoded = _decode(stdout)

    assert decoded is not None
    files, tests, code, test_files = decoded
    assert code == 0
    assert [item.path for item in files] == ["app.py"]
    assert [test["outcome"] for test in tests] == [
        "passed",
        "failed",
        "skipped",
        "error",
        "xfail",
        "xpass",
    ]
    assert test_files == (("test_a.py::test_xfail", ("app.py",)),)
