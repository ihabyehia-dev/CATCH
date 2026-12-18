"""Shared helpers for the CATCH test suite."""

from pathlib import Path


def write(root: Path, relative: str, content: str, encoding: str = "utf-8") -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding=encoding, newline="")
    return path
