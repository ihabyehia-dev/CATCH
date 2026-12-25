"""CATCH Intelligence: optional, untrusted, schema-validated AI assistance."""

from catch.intelligence.provider import (
    AIProvider,
    AIRequest,
    AIResponse,
    FakeProvider,
    OllamaProvider,
    ProviderError,
    ProviderResponseError,
    ProviderUnavailableError,
)
from catch.intelligence.tasks import (
    AISuggestion,
    AITask,
    build_prompt,
    minimize_source,
    redact_secrets,
    run_ai_task,
    validate_response,
)

__all__ = [
    "AIProvider",
    "AIRequest",
    "AIResponse",
    "AISuggestion",
    "AITask",
    "FakeProvider",
    "OllamaProvider",
    "ProviderError",
    "ProviderResponseError",
    "ProviderUnavailableError",
    "build_prompt",
    "minimize_source",
    "redact_secrets",
    "run_ai_task",
    "validate_response",
]
