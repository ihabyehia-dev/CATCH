"""Versioned, content-addressed envelopes for deterministic Lens reports.

The digest covers the canonical serialized report, not filesystem contents.
It is suitable for comparing identical reports, not for authenticating them.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from catch.lens.models import RepositoryAnalysis

ENVELOPE_SCHEMA_VERSION = 1
DIGEST_ALGORITHM = "sha256"


def canonical_json(value: dict[str, Any]) -> bytes:
    """Encode a report reproducibly, independent of dict insertion order."""
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode("ascii")


@dataclass(frozen=True)
class AnalysisEnvelope:
    """An immutable wrapper with an integrity-checkable report digest."""

    schema_version: int
    digest_algorithm: str
    digest: str
    report: RepositoryAnalysis

    @classmethod
    def from_analysis(cls, analysis: RepositoryAnalysis) -> AnalysisEnvelope:
        digest = hashlib.sha256(canonical_json(analysis.to_dict())).hexdigest()
        return cls(
            schema_version=ENVELOPE_SCHEMA_VERSION,
            digest_algorithm=DIGEST_ALGORITHM,
            digest=digest,
            report=analysis,
        )

    def verify(self) -> bool:
        expected = hashlib.sha256(canonical_json(self.report.to_dict())).hexdigest()
        return (
            self.schema_version == ENVELOPE_SCHEMA_VERSION
            and self.digest_algorithm == DIGEST_ALGORITHM
            and self.digest == expected
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "digest_algorithm": self.digest_algorithm,
            "digest": self.digest,
            "report": self.report.to_dict(),
        }
