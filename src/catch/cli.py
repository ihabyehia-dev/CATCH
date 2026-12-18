"""Command-line entry point for the package foundation."""

from __future__ import annotations

import argparse
from collections.abc import Sequence

from catch import __version__


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="catch",
        description="CATCH software testing toolkit (package foundation).",
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    parser.parse_args(argv)
    parser.print_help()
    return 0
