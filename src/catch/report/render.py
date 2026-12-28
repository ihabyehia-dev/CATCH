"""Standalone, deterministic, script-free HTML and terminal reporting."""

from __future__ import annotations

import html
import json
import os
import tempfile
from pathlib import Path
from typing import Any

REPORT_SCHEMA_VERSION = 1
MAX_INPUT_BYTES = 16_000_000
MAX_HTML_BYTES = 16_000_000
_DATA_PREVIEW_CHARS = 20_000

_OVERALL = frozenset({"passed", "failed", "inconclusive", "infrastructure-error"})
_STAGE_STATUSES = frozenset(
    {
        "passed",
        "failed",
        "skipped",
        "unsupported",
        "inconclusive",
        "infrastructure-error",
    }
)
_CSS = """
:root { color-scheme: light dark; --fg:#182026; --bg:#f6f8fa; --card:#ffffff;
  --muted:#57606a; --border:#d0d7de; --pass:#1a7f37; --fail:#cf222e;
  --warn:#9a6700; --infra:#8250df; }
@media (prefers-color-scheme: dark) { :root { --fg:#e6edf3; --bg:#0d1117;
  --card:#161b22; --muted:#8b949e; --border:#30363d; --pass:#3fb950;
  --fail:#f85149; --warn:#d29922; --infra:#bc8cff; } }
* { box-sizing: border-box; }
body { margin:0; font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  background:var(--bg); color:var(--fg); line-height:1.5; }
main { max-width: 1100px; margin: 0 auto; padding: 1rem; }
header, section { background:var(--card); border:1px solid var(--border);
  border-radius: 10px; padding: 1rem; margin-bottom: 1rem; }
h1, h2, h3 { margin-top: 0; overflow-wrap: anywhere; }
.badge { display:inline-block; padding:0.15rem 0.6rem; border-radius:999px;
  border:1px solid currentColor; font-weight:600; font-size:0.9rem; }
.status-passed { color: var(--pass); }
.status-failed { color: var(--fail); }
.status-inconclusive, .status-skipped, .status-unsupported { color: var(--warn); }
.status-infrastructure-error { color: var(--infra); }
.table-wrap { overflow-x:auto; }
table { border-collapse: collapse; width:100%; margin:0.5rem 0; }
caption { text-align:left; font-weight:600; padding-bottom:0.4rem; }
th, td { border:1px solid var(--border); padding:0.45rem 0.6rem;
  text-align:left; vertical-align:top; overflow-wrap:anywhere; }
th { background: color-mix(in srgb, var(--bg) 70%, transparent); }
code, pre { font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  font-size: 0.88rem; }
pre { white-space: pre-wrap; overflow-wrap:anywhere; padding:0.6rem;
  border:1px solid var(--border); border-radius:6px; }
details { margin-top: 0.5rem; }
.muted { color: var(--muted); }
.grid { display:grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 0.75rem; }
.metric { border:1px solid var(--border); border-radius:8px; padding:0.7rem; }
.metric strong { display:block; font-size:1.3rem; }
@media (max-width: 600px) { main { padding: 0.5rem; } header, section { padding: 0.75rem; } }
""".strip()


def _esc(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        text = "True" if value else "False"
    elif isinstance(value, (dict, list)):
        text = json.dumps(value, sort_keys=True, ensure_ascii=True)
    else:
        text = str(value)
    return html.escape(text[:5000], quote=True)


def _status_slug(value: str) -> str:
    return value if value in _STAGE_STATUSES | _OVERALL else "inconclusive"


def validate_report(data: Any) -> dict[str, Any]:
    """Validate the bounded verification-report JSON shape."""
    if not isinstance(data, dict):
        raise ValueError("Unsupported or invalid CATCH verification report")
    schema = data.get("schema_version")
    if type(schema) is not int or schema != 1:
        raise ValueError("Unsupported or invalid CATCH verification report")
    if data.get("overall") not in _OVERALL:
        raise ValueError("Invalid overall verification status")
    stages = data.get("stages")
    gates = data.get("gates")
    if not isinstance(stages, list) or len(stages) > 100:
        raise ValueError("Invalid verification report stages")
    if not isinstance(gates, list) or len(gates) > 100:
        raise ValueError("Invalid verification report gates")
    for stage in stages:
        if (
            not isinstance(stage, dict)
            or not isinstance(stage.get("name"), str)
            or stage.get("status") not in _STAGE_STATUSES
            or not isinstance(stage.get("summary"), str)
        ):
            raise ValueError("Invalid verification stage entry")
    for gate in gates:
        if (
            not isinstance(gate, dict)
            or not isinstance(gate.get("name"), str)
            or not isinstance(gate.get("passed"), bool)
        ):
            raise ValueError("Invalid quality gate entry")
    return data


def terminal_report(data: dict[str, Any]) -> str:
    checked = validate_report(data)
    overall = str(checked["overall"])
    lines = [
        "CATCH verification report",
        f"overall: {overall}",
        f"backend: {_plain(checked.get('backend'))}",
    ]
    lines.append("gates:")
    gates = checked["gates"]
    if not gates:
        lines.append("  (no gates evaluated)")
    for gate in gates:
        mark = "PASS" if gate["passed"] else "FAIL"
        lines.append(
            f"  [{mark}] {_plain(gate['name'])}: {_plain(gate.get('message', ''))}"
        )
    lines.append("stages:")
    stages = checked["stages"]
    if not stages:
        lines.append("  (no stages executed)")
    for stage in stages:
        lines.append(
            f"  [{stage['status']}] {_plain(stage['name'])}: {_plain(stage['summary'])}"
        )
        if stage.get("error"):
            lines.append(f"      error: {_plain(stage['error'])}")
    return "\n".join(lines)


def _plain(value: Any) -> str:
    text = "" if value is None else str(value)
    return "".join(
        char if char.isprintable() else ascii(char)[1:-1] for char in text[:5000]
    )


def _preview(data: Any) -> str:
    try:
        rendered = json.dumps(data, indent=2, sort_keys=True, ensure_ascii=True)
    except (TypeError, ValueError):
        rendered = "[unserializable data]"
    if len(rendered) > _DATA_PREVIEW_CHARS:
        return rendered[:_DATA_PREVIEW_CHARS] + "\n...[truncated]"
    return rendered


def _stage_section(stage: dict[str, Any]) -> str:
    name = str(stage["name"])
    status = str(stage["status"])
    parts = [
        "<section>",
        f'<h3>{_esc(name)} <span class="badge status-{_status_slug(status)}">'
        f"{_esc(status)}</span></h3>",
        f"<p>{_esc(stage.get('summary'))}</p>",
    ]
    if stage.get("error"):
        parts.append(f"<p><strong>Error:</strong> {_esc(stage['error'])}</p>")
    data = stage.get("data")
    if not isinstance(data, dict):
        data = {}
    if name == "execution" and isinstance(data.get("counts"), dict):
        counts = data["counts"]
        metrics = "".join(
            f'<div class="metric"><span class="muted">{_esc(key)}</span>'
            f"<strong>{_esc(counts[key])}</strong></div>"
            for key in sorted(counts)
        )
        parts.append(f'<div class="grid">{metrics}</div>')
    if name == "diagnostics":
        report = data.get("report")
        if isinstance(report, dict):
            items = report.get("items")
            if isinstance(items, list) and items:
                rows = []
                for item in items[:200]:
                    if not isinstance(item, dict):
                        continue
                    rows.append(
                        "<tr>"
                        f"<td>{_esc(item.get('category'))}</td>"
                        f"<td>{_esc(item.get('test_id'))}</td>"
                        f"<td>{_esc(item.get('exception_type'))}</td>"
                        f"<td>{_esc(item.get('location'))}</td>"
                        f"<td><strong>Observed:</strong> {_esc(item.get('observed'))}"
                        f"<br><strong>Inferred:</strong> {_esc(item.get('inferred'))}</td>"
                        "</tr>"
                    )
                parts.append(
                    '<div class="table-wrap"><table>'
                    "<caption>Failure diagnostics (observed facts vs inferred explanations)</caption>"
                    '<thead><tr><th scope="col">Category</th><th scope="col">Test</th>'
                    '<th scope="col">Exception</th><th scope="col">Location</th>'
                    '<th scope="col">Evidence</th></tr></thead><tbody>'
                    + "".join(rows)
                    + "</tbody></table></div>"
                )
            else:
                parts.append(
                    '<p class="muted">No failed or error test records were observed in diagnostics.</p>'
                )
    if name == "coverage":
        percent = data.get("percent")
        if percent is None:
            parts.append(
                '<p class="muted">Coverage data is unavailable or incomplete.</p>'
            )
        else:
            parts.append(
                '<div class="grid"><div class="metric"><span class="muted">Line coverage</span>'
                f"<strong>{_esc(percent)}%</strong></div></div>"
            )
            sources = data.get("sources")
            if isinstance(sources, list) and sources:
                parts.append(
                    '<p class="muted">Measured source: '
                    + _esc(", ".join(str(item) for item in sources[:100]))
                    + "</p>"
                )
            files = data.get("files")
            if isinstance(files, list) and files:
                coverage_rows = "".join(
                    f"<tr><td>{_esc(item.get('path'))}</td>"
                    f"<td>{_esc(item.get('percent'))}</td>"
                    f"<td>{_esc(len(item.get('covered_lines', [])))}"
                    f" / {_esc(len(item.get('executable_lines', [])))}</td></tr>"
                    for item in files[:500]
                    if isinstance(item, dict)
                )
                parts.append(
                    '<div class="table-wrap"><table>'
                    "<caption>Coverage by file</caption><thead><tr>"
                    '<th scope="col">File</th><th scope="col">Percent</th>'
                    '<th scope="col">Covered lines</th></tr></thead><tbody>'
                    + coverage_rows
                    + "</tbody></table></div>"
                )
    if name == "mutation":
        score = data.get("score")
        raw_counts = data.get("counts")
        mutation_counts: dict[str, Any] = (
            raw_counts if isinstance(raw_counts, dict) else {}
        )
        if score is None:
            parts.append(
                '<p class="muted">Mutation score is unavailable (no evaluable mutants or baseline failed).</p>'
            )
        else:
            parts.append(
                '<div class="grid"><div class="metric"><span class="muted">Mutation score</span>'
                f"<strong>{_esc(score)}%</strong></div>"
                + "".join(
                    f'<div class="metric"><span class="muted">{_esc(key)}</span>'
                    f"<strong>{_esc(value)}</strong></div>"
                    for key, value in sorted(mutation_counts.items())
                )
                + "</div>"
            )
        results = data.get("results")
        if isinstance(results, list) and results:
            mutation_rows = "".join(
                f"<tr><td>{_esc(item.get('file'))}:{_esc(item.get('line'))}</td>"
                f"<td>{_esc(item.get('operator'))}</td>"
                f"<td>{_esc(item.get('description'))}</td>"
                f"<td>{_esc(item.get('status'))}</td>"
                f"<td>{_esc(item.get('detail'))}</td></tr>"
                for item in results[:500]
                if isinstance(item, dict)
            )
            parts.append(
                '<div class="table-wrap"><table><caption>Mutants</caption><thead><tr>'
                '<th scope="col">Location</th><th scope="col">Operator</th>'
                '<th scope="col">Mutation</th><th scope="col">Status</th>'
                '<th scope="col">Detail</th></tr></thead><tbody>'
                + mutation_rows
                + "</tbody></table></div>"
            )
    if name == "ai":
        parts.append(
            '<p class="muted">Optional AI text is untrusted, unverified advisory '
            "content. CATCH never executes or applies it.</p>"
        )
    parts.append(
        "<details><summary>Structured stage data</summary><pre>"
        + html.escape(_preview(data), quote=True)
        + "</pre></details>"
    )
    parts.append("</section>")
    return "\n".join(parts)


def html_report(data: dict[str, Any]) -> str:
    """Render a self-contained, escaped, script-free HTML verification report."""
    checked = validate_report(data)
    overall = str(checked["overall"])
    stages = checked["stages"]
    gates = checked["gates"]
    gate_rows = "".join(
        "<tr>"
        f"<td>{_esc(gate.get('name'))}</td>"
        f'<td class="status-{"passed" if gate.get("passed") else "failed"}">'
        f"{'PASS' if gate.get('passed') else 'FAIL'}</td>"
        f"<td>{_esc(gate.get('observed'))}</td>"
        f"<td>{_esc(gate.get('threshold'))}</td>"
        f"<td>{_esc(gate.get('message', ''))}</td>"
        "</tr>"
        for gate in gates
        if isinstance(gate, dict)
    )
    stage_rows = "".join(
        "<tr>"
        f"<td>{_esc(stage.get('name'))}</td>"
        f'<td class="status-{_status_slug(str(stage.get("status")) if stage.get("status") in _STAGE_STATUSES else "inconclusive")}">'
        f"{_esc(stage.get('status'))}</td>"
        f"<td>{_esc(stage.get('summary'))}</td>"
        "</tr>"
        for stage in stages
        if isinstance(stage, dict)
    )
    stage_sections = "\n".join(
        _stage_section(stage) for stage in stages if isinstance(stage, dict)
    )
    if not stage_sections:
        stage_sections = '<section><p class="muted">No verification stages were executed or recorded.</p></section>'
    notes = checked.get("notes")
    notes_html = ""
    if isinstance(notes, list) and notes:
        notes_html = (
            "<section><h2>Notes</h2><ul>"
            + "".join(f"<li>{_esc(note)}</li>" for note in notes)
            + "</ul></section>"
        )
    gate_table = (
        '<div class="table-wrap"><table><caption>Quality gates</caption><thead><tr>'
        '<th scope="col">Gate</th><th scope="col">Result</th>'
        '<th scope="col">Observed</th><th scope="col">Threshold</th>'
        '<th scope="col">Message</th></tr></thead><tbody>'
        + gate_rows
        + "</tbody></table></div>"
        if gate_rows
        else '<p class="muted">No quality gates were evaluated.</p>'
    )
    stage_table = (
        '<div class="table-wrap"><table><caption>Verification stages</caption><thead><tr>'
        '<th scope="col">Stage</th><th scope="col">Status</th>'
        '<th scope="col">Summary</th></tr></thead><tbody>'
        + stage_rows
        + "</tbody></table></div>"
        if stage_rows
        else '<p class="muted">No verification stages were recorded.</p>'
    )
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'\">\n"
        "<title>CATCH verification report</title>\n"
        f"<style>\n{_CSS}\n</style>\n</head>\n<body>\n<main>\n"
        "<header>\n<h1>CATCH verification report</h1>\n"
        f'<p><span class="badge status-{_status_slug(overall)}">Overall: {_esc(overall)}</span></p>\n'
        f'<p class="muted">Backend: {_esc(checked.get("backend"))} · '
        f"Complete: {_esc(checked.get('complete'))} · Root: {_esc(checked.get('root'))}</p>\n"
        "</header>\n"
        f"<section>\n<h2>Overview</h2>\n{stage_table}\n</section>\n"
        f"<section>\n<h2>Quality gates</h2>\n{gate_table}\n</section>\n"
        f"{notes_html}\n"
        f"<h2>Stage details</h2>\n{stage_sections}\n"
        '<footer><p class="muted">Generated locally by CATCH. All untrusted values are '
        "HTML-escaped. Missing data is shown as unavailable, never inferred as passing.</p></footer>\n"
        "</main>\n</body>\n</html>\n"
    )


def write_text_file(path: Path, text: str, *, max_bytes: int = MAX_HTML_BYTES) -> None:
    """Atomically write a report; refuse symlinks, directories and oversize output."""
    encoded = text.encode("utf-8")
    if len(encoded) > max_bytes:
        raise ValueError("Report output exceeds size limit")
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("Unsafe report destination")
    if not path.parent.is_dir():
        raise ValueError("Report parent directory does not exist")
    descriptor, temporary = tempfile.mkstemp(prefix=".catch-report-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def read_report_file(path: Path) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_INPUT_BYTES:
        raise ValueError("Report file unavailable or unsafe")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise ValueError("Report file is not valid JSON") from exc
    return validate_report(data)
