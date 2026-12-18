"""Typed exceptions raised by CATCH."""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path


class CatchError(Exception):
    """Base class for every error raised deliberately by CATCH."""


class InvalidPathReason(StrEnum):
    NOT_FOUND = "not-found"
    NOT_A_DIRECTORY = "not-a-directory"
    UNRESOLVED = "unresolved"


class InvalidRepositoryError(CatchError):
    """Raised when the root path cannot be used as a repository root."""

    def __init__(self, path: Path | str, reason: InvalidPathReason) -> None:
        self.path = Path(path)
        self.reason = reason
        super().__init__(f"{self.path}: {self.message}")

    @property
    def message(self) -> str:
        if self.reason is InvalidPathReason.NOT_FOUND:
            return "path does not exist"
        if self.reason is InvalidPathReason.NOT_A_DIRECTORY:
            return "path is not a directory"
        return "path could not be resolved"
