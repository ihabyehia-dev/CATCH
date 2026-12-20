from enum import StrEnum


class ExecutionOutcome(StrEnum):
    SUCCESS = "success"
    FAILED = "failed"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"
    INFRASTRUCTURE_FAILURE = "infrastructure-failure"
    BACKEND_UNAVAILABLE = "backend-unavailable"
    POLICY_VIOLATION = "policy-violation"
    RESOURCE_EXHAUSTED = "resource-exhausted"
