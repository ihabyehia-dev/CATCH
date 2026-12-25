"""CATCH Dashboard reporting: terminal, JSON and standalone HTML."""

from catch.report.render import (
    REPORT_SCHEMA_VERSION,
    html_report,
    read_report_file,
    terminal_report,
    validate_report,
    write_text_file,
)

__all__ = [
    "REPORT_SCHEMA_VERSION",
    "html_report",
    "read_report_file",
    "terminal_report",
    "validate_report",
    "write_text_file",
]
