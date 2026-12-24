"""CATCH Sentinel: structured failure diagnostics."""

from catch.sentinel.diagnostics import (
    SENTINEL_SCHEMA_VERSION,
    DiagnosticGroup,
    DiagnosticItem,
    DiagnosticReport,
    FailureCategory,
    TracebackFrame,
    build_diagnostic_report,
    compare_reports,
    ingest_coverage_result,
    ingest_pytest_result,
    load_report,
    render_text,
    write_report,
)

__all__ = [
    "SENTINEL_SCHEMA_VERSION",
    "DiagnosticGroup",
    "DiagnosticItem",
    "DiagnosticReport",
    "FailureCategory",
    "TracebackFrame",
    "build_diagnostic_report",
    "compare_reports",
    "ingest_coverage_result",
    "ingest_pytest_result",
    "load_report",
    "render_text",
    "write_report",
]
