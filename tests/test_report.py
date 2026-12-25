"""Phase 10 Dashboard tests: honest, escaped terminal/JSON/HTML reporting."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from catch.report import (
    REPORT_SCHEMA_VERSION,
    html_report,
    read_report_file,
    terminal_report,
    validate_report,
    write_text_file,
)
from catch.report.render import MAX_HTML_BYTES, MAX_INPUT_BYTES


def _base_report() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "root": ".",
        "backend": "local",
        "overall": "passed",
        "complete": True,
        "stages": [
            {
                "name": "analysis",
                "status": "passed",
                "summary": "3 files, 0 diagnostics",
                "error": "",
                "data": {"statistics": {"files_total": 3}},
            }
        ],
        "gates": [
            {
                "name": "completion",
                "passed": True,
                "message": "all enabled verification stages produced conclusive results",
                "observed": [],
                "threshold": [],
            }
        ],
        "notes": [
            "AI stages are advisory, unverified suggestions and never affect overall status."
        ],
    }


def _full_report() -> dict[str, Any]:
    payload = _base_report()
    payload["stages"] = [
        {
            "name": "execution",
            "status": "failed",
            "summary": "1 failed, 2 passed",
            "error": "",
            "data": {"counts": {"passed": 2, "failed": 1, "skipped": 0, "error": 0}},
        },
        {
            "name": "diagnostics",
            "status": "passed",
            "summary": "1 diagnostic item in 1 group",
            "data": {
                "report": {
                    "items": [
                        {
                            "category": "assertion-failure",
                            "test_id": "tests/test_a.py::test_add",
                            "exception_type": "AssertionError",
                            "location": "tests/test_a.py:4",
                            "observed": ["pytest reported failed"],
                            "inferred": ["possible assertion mismatch"],
                        }
                    ]
                }
            },
        },
        {
            "name": "coverage",
            "status": "passed",
            "summary": "line coverage 75.0%",
            "data": {
                "percent": 75.0,
                "files": [
                    {
                        "path": "calc.py",
                        "percent": 75.0,
                        "covered_lines": [1, 2, 3],
                        "executable_lines": [1, 2, 3, 4],
                    }
                ],
            },
        },
        {
            "name": "mutation",
            "status": "passed",
            "summary": "mutation score 50.0% (1 killed, 1 survived)",
            "data": {
                "score": 50.0,
                "counts": {"killed": 1, "survived": 1},
                "results": [
                    {
                        "file": "calc.py",
                        "line": 2,
                        "operator": "arithmetic",
                        "description": "Add -> Sub",
                        "status": "killed",
                        "detail": "tests failed",
                    }
                ],
            },
        },
        {
            "name": "ai",
            "status": "passed",
            "summary": "advisory AI interpretation produced (unverified)",
            "data": {"content": {"summary": "advisory"}},
        },
    ]
    payload["overall"] = "failed"
    payload["complete"] = False
    payload["gates"].append(
        {
            "name": "test-failures",
            "passed": False,
            "message": "observed 1 failed test record(s); maximum 0",
            "observed": 1,
            "threshold": 0,
        }
    )
    return payload


def test_validate_report_requires_schema_and_typed_shape() -> None:
    assert validate_report(_base_report())["schema_version"] == 1
    assert REPORT_SCHEMA_VERSION == 1
    invalid: list[Any] = [
        None,
        [],
        {},
        {**_base_report(), "schema_version": 2},
        {**_base_report(), "schema_version": True},
        {**_base_report(), "overall": "unknown"},
        {**_base_report(), "stages": "none"},
        {**_base_report(), "gates": {}},
        {**_base_report(), "stages": [{"name": "x", "status": "passed"}]},
        {**_base_report(), "stages": [{"name": 1, "status": "passed", "summary": "s"}]},
        {
            **_base_report(),
            "stages": [{"name": "x", "status": "weird", "summary": "s"}],
        },
        {**_base_report(), "gates": [{"name": "g", "passed": "yes"}]},
        {**_base_report(), "stages": [{} for _ in range(101)]},
    ]
    for payload in invalid:
        with pytest.raises(ValueError):
            validate_report(payload)


def test_terminal_report_is_readable_and_sanitizes_control_characters() -> None:
    payload = _base_report()
    payload["stages"][0]["summary"] = "unsafe \x1b[31mred\x1b[0m and \x00nul"
    text = terminal_report(payload)
    assert "CATCH verification report" in text
    assert "overall: passed" in text
    assert "[PASS] completion:" in text
    assert "[passed] analysis: unsafe" in text
    assert "\x1b" not in text
    assert "\x00" not in text
    empty = terminal_report(
        {
            "schema_version": 1,
            "overall": "inconclusive",
            "backend": None,
            "stages": [],
            "gates": [],
        }
    )
    assert "(no gates evaluated)" in empty
    assert "(no stages executed)" in empty
    assert "overall: inconclusive" in empty


def test_html_report_escapes_all_untrusted_fields_and_has_no_scripts() -> None:
    payload = _full_report()
    attack = '<script>alert("x")</script><img src=x onerror=alert(1)>'
    payload["root"] = attack
    payload["backend"] = attack
    payload["notes"] = [attack]
    payload["stages"][0]["summary"] = attack
    payload["stages"][0]["error"] = attack
    payload["stages"][0]["data"]["counts"]["evil<key>"] = attack
    payload["gates"][0]["message"] = attack
    payload["gates"][0]["name"] = attack
    payload["stages"][1]["data"]["report"]["items"][0].update(
        {
            "test_id": attack,
            "category": attack,
            "exception_type": attack,
            "location": attack,
            "observed": [attack],
            "inferred": [attack],
        }
    )
    payload["stages"][2]["data"]["files"][0]["path"] = attack
    payload["stages"][3]["data"]["results"][0].update(
        {
            "file": attack,
            "operator": attack,
            "description": attack,
            "status": attack,
            "detail": attack,
        }
    )
    payload["stages"][3]["data"]["counts"]["killed<script>"] = attack
    rendered = html_report(payload)
    assert rendered.startswith("<!DOCTYPE html>")
    assert "<script" not in rendered.lower()
    assert "<img" not in rendered.lower()
    assert "javascript:" not in rendered.lower()
    assert "&lt;script&gt;" in rendered
    assert "&lt;img src=x onerror=alert(1)&gt;" in rendered
    # The escaped payload is inert text, not an executable attribute.
    assert "<img src=x" not in rendered
    assert "http://" not in rendered
    assert "https://" not in rendered
    assert "Content-Security-Policy" in rendered
    assert rendered.count("<!DOCTYPE html>") == 1
    assert rendered.endswith("</html>\n")


def test_html_report_renders_observed_evidence_and_honest_missing_data() -> None:
    rendered = html_report(_full_report())
    for expected in (
        "Overall: failed",
        "Quality gates",
        "Verification stages",
        ">failed<",
        "Observed:",
        "Inferred:",
        "tests/test_a.py::test_add",
        "AssertionError",
        "Line coverage",
        "75.0%",
        "calc.py",
        "Coverage by file",
        "Mutation score",
        "50.0%",
        "Add -&gt; Sub",
        "Mutants",
        "Optional AI text is untrusted, unverified advisory",
        "<style>",
        "prefers-color-scheme: dark",
        "viewport",
    ):
        assert expected in rendered
    assert "<form" not in rendered
    assert "<iframe" not in rendered

    missing = _base_report()
    missing["stages"] = [
        {"name": "coverage", "status": "skipped", "summary": "no coverage", "data": {}},
        {
            "name": "mutation",
            "status": "inconclusive",
            "summary": "no mutants",
            "data": {},
        },
        {
            "name": "diagnostics",
            "status": "passed",
            "summary": "none",
            "data": {"report": {"items": []}},
        },
    ]
    missing["gates"] = []
    missing_html = html_report(missing)
    assert "Coverage data is unavailable or incomplete." in missing_html
    assert "Mutation score is unavailable" in missing_html
    assert (
        "No failed or error test records were observed in diagnostics." in missing_html
    )
    assert "No quality gates were evaluated." in missing_html
    assert "0.0%" not in missing_html

    empty = html_report(
        {
            "schema_version": 1,
            "overall": "inconclusive",
            "stages": [],
            "gates": [],
        }
    )
    assert "No verification stages were executed or recorded." in empty
    assert "No verification stages were recorded." in empty
    assert "unavailable" not in empty.lower() or "never inferred" in empty.lower()


def test_html_report_bounds_large_stage_data_preview() -> None:
    payload = _base_report()
    payload["stages"][0]["data"] = {"blob": ["x" * 100 for _ in range(1000)]}
    rendered = html_report(payload)
    assert "...[truncated]" in rendered
    assert len(rendered) < 200_000


def test_write_and_read_report_roundtrip_and_validation(tmp_path: Path) -> None:
    payload = _full_report()
    path = tmp_path / "report.json"
    write_text_file(path, json.dumps(payload))
    loaded = read_report_file(path)
    assert loaded == payload
    assert terminal_report(loaded).startswith("CATCH verification report")
    assert html_report(loaded).startswith("<!DOCTYPE html>")
    replacement = tmp_path / "replacement.txt"
    write_text_file(replacement, "first")
    write_text_file(replacement, "second")
    assert replacement.read_text(encoding="utf-8") == "second"
    assert [
        entry.name
        for entry in tmp_path.iterdir()
        if entry.name.startswith(".catch-report-")
    ] == []


def test_write_text_file_rejects_unsafe_and_oversized_outputs(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        write_text_file(tmp_path / "missing" / "out.txt", "x")
    with pytest.raises(ValueError):
        write_text_file(tmp_path, "x")
    target = tmp_path / "target.txt"
    target.write_text("keep", encoding="utf-8")
    link = tmp_path / "link.txt"
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation is not permitted in this environment")
    with pytest.raises(ValueError):
        write_text_file(link, "x")
    with pytest.raises(ValueError):
        read_report_file(link)
    assert target.read_text(encoding="utf-8") == "keep"
    assert not link.is_symlink() or target.read_text(encoding="utf-8") == "keep"


def test_write_and_read_report_enforce_size_limits(tmp_path: Path) -> None:
    path = tmp_path / "big.html"
    with pytest.raises(ValueError, match="size limit"):
        write_text_file(path, "x" * (MAX_HTML_BYTES + 1))
    assert not path.exists()
    big_input = tmp_path / "big.json"
    with big_input.open("wb") as stream:
        stream.truncate(MAX_INPUT_BYTES + 1)
    with pytest.raises(ValueError):
        read_report_file(big_input)


@pytest.mark.parametrize(
    "content",
    [
        b"{not json",
        b"[]",
        b'{"schema_version": 2}',
        b"\xff\xfe\x00",
    ],
)
def test_read_report_file_rejects_malformed_content(
    tmp_path: Path, content: bytes
) -> None:
    path = tmp_path / "bad.json"
    path.write_bytes(content)
    with pytest.raises(ValueError):
        read_report_file(path)


def test_read_report_file_rejects_missing_and_directory(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        read_report_file(tmp_path / "missing.json")
    with pytest.raises(ValueError):
        read_report_file(tmp_path)


def test_report_has_strict_csp_and_escapes_untrusted_html() -> None:
    report = _base_report()
    report["notes"] = ["<img src=x onerror=alert(1)>"]
    rendered = html_report(report)
    assert 'http-equiv="Content-Security-Policy"' in rendered
    assert "default-src 'none'" in rendered
    assert "base-uri 'none'" in rendered
    assert "<img src=x" not in rendered
    assert "&lt;img src=x" in rendered
