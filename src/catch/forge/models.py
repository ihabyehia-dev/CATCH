"""Typed models for deterministic CATCH Forge test generation."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

FORGE_SCHEMA_VERSION = 1


class TestKind(StrEnum):
    """How a candidate test's expected value was derived."""

    CONTRACT = "contract"
    TYPE_DERIVED = "type-derived"
    CHARACTERIZATION = "characterization"
    SUGGESTED = "suggested"


@dataclass(frozen=True, slots=True)
class TestCandidate:
    module_path: str
    function_name: str
    qualified_name: str
    test_name: str
    kind: TestKind
    line: int
    code: str
    reason: str
    requires_review: bool

    @property
    def candidate_id(self) -> str:
        return f"{self.module_path}::{self.qualified_name}::{self.test_name}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": FORGE_SCHEMA_VERSION,
            "id": self.candidate_id,
            "module_path": self.module_path,
            "function_name": self.function_name,
            "qualified_name": self.qualified_name,
            "test_name": self.test_name,
            "kind": self.kind.value,
            "line": self.line,
            "reason": self.reason,
            "requires_review": self.requires_review,
            "code": self.code,
        }


@dataclass(frozen=True, slots=True)
class UnsupportedFunction:
    module_path: str
    function_name: str
    line: int
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "module_path": self.module_path,
            "function_name": self.function_name,
            "line": self.line,
            "reason": self.reason,
        }


@dataclass(frozen=True, slots=True)
class GeneratedModule:
    module_path: str
    destination: str
    candidates: tuple[TestCandidate, ...]
    unsupported: tuple[UnsupportedFunction, ...]
    source_code: str
    syntax_valid: bool
    source_sha256: str
    collision: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": FORGE_SCHEMA_VERSION,
            "module_path": self.module_path,
            "destination": self.destination,
            "syntax_valid": self.syntax_valid,
            "source_sha256": self.source_sha256,
            "collision": self.collision,
            "candidates": [candidate.to_dict() for candidate in self.candidates],
            "unsupported": [item.to_dict() for item in self.unsupported],
            "source_code": self.source_code,
        }
