"""CATCH Verify: unified verification orchestration and quality gates."""

from catch.verify.engine import run_verification
from catch.verify.models import (
    VERIFY_SCHEMA_VERSION,
    GateOutcome,
    OverallStatus,
    StageResult,
    StageStatus,
    VerificationReport,
    VerifyOptions,
)

__all__ = [
    "VERIFY_SCHEMA_VERSION",
    "GateOutcome",
    "OverallStatus",
    "StageResult",
    "StageStatus",
    "VerificationReport",
    "VerifyOptions",
    "run_verification",
]
