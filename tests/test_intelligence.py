"""Phase 8 Intelligence tests: providers, schemas, redaction and privacy gates."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, ClassVar

import pytest

from catch.intelligence import (
    AIRequest,
    AITask,
    FakeProvider,
    OllamaProvider,
    ProviderResponseError,
    ProviderUnavailableError,
    build_prompt,
    minimize_source,
    redact_secrets,
    run_ai_task,
    validate_response,
)
from catch.intelligence.provider import MAX_RESPONSE_BYTES
from catch.intelligence.tasks import MAX_CONTEXT_CHARS, MAX_MODEL_TEXT_BYTES

_SOURCE_TASKS = {
    AITask.SUGGEST_TESTS,
    AITask.SUGGEST_IMPROVEMENTS,
    AITask.DISCOVER_EDGE_CASES,
    AITask.SUMMARIZE_SOURCE,
}


def _valid_payload(task: AITask) -> dict[str, Any]:
    if task in (AITask.SUGGEST_TESTS, AITask.SUGGEST_IMPROVEMENTS):
        return {
            "suggestions": [
                {
                    "title": "Boundary case",
                    "rationale": "Exercise zero",
                    "example_code": "assert f(0) == 0",
                }
            ]
        }
    if task is AITask.DISCOVER_EDGE_CASES:
        return {
            "edge_cases": [
                {"input": "0", "expected": "0", "rationale": "zero boundary"}
            ]
        }
    if task is AITask.EXPLAIN_FAILURE:
        return {
            "observations": ["test failed"],
            "hypotheses": ["boundary is wrong"],
            "recommendations": ["inspect code"],
        }
    if task is AITask.SUMMARIZE_SOURCE:
        return {"summary": "Adds numbers.", "key_points": ["pure function"]}
    if task is AITask.ANALYZE_MUTATION_SURVIVORS:
        return {
            "survivors": [
                {
                    "mutant": "add->sub",
                    "possible_explanation": "not covered",
                    "suggested_test": "assert add(1, 2) == 3",
                }
            ]
        }
    return {
        "summary": "Verification passed.",
        "risks": ["none observed"],
        "next_steps": ["review"],
    }


def _run(task: AITask, provider: FakeProvider) -> dict[str, Any]:
    source = "def add(a: int, b: int) -> int:\n    return a + b\n"
    if task in _SOURCE_TASKS:
        suggestion = run_ai_task(
            task,
            provider,
            source=source,
            context="verification context",
            transmit_source=True,
        )
    else:
        suggestion = run_ai_task(
            task,
            provider,
            context="verification context",
            transmit_source=True,
        )
    payload = suggestion.to_dict()
    assert payload["status"] == "unverified-suggestion"
    assert payload["verified"] is False
    assert payload["task"] == task.value
    assert payload["provider"] == "fake"
    assert payload["model"] == "fake-deterministic"
    assert any("untrusted" in warning.lower() for warning in payload["warnings"])
    assert validate_response(task, payload["content"]) == payload["content"]
    assert json.loads(json.dumps(payload)) == payload
    return payload


def test_fake_provider_supports_every_task_with_unverified_label() -> None:
    provider = FakeProvider()
    for task in AITask:
        _run(task, provider)
    assert len(provider.requests) == len(AITask)
    assert {request.task for request in provider.requests} == {
        task.value for task in AITask
    }
    assert all(
        "untrusted repository data" in request.prompt for request in provider.requests
    )


def test_fake_provider_wiring_is_deterministic_and_schema_strict() -> None:
    payload = _run(AITask.INTERPRET_VERIFICATION, FakeProvider())
    assert payload == _run(AITask.INTERPRET_VERIFICATION, FakeProvider())
    assert payload["content"]["summary"].startswith("Offline fake provider")


@pytest.mark.parametrize("task", list(AITask))
def test_validate_response_accepts_and_enforces_strict_schema(task: AITask) -> None:
    assert validate_response(task, _valid_payload(task)) == _valid_payload(task)
    payload = _valid_payload(task)
    key = next(iter(payload))
    with pytest.raises(ProviderResponseError):
        validate_response(task, {**payload, "extra": "not allowed"})
    with pytest.raises(ProviderResponseError):
        validate_response(task, {})
    wrong_value: Any = "wrong-type" if isinstance(payload[key], list) else 123
    with pytest.raises(ProviderResponseError):
        validate_response(task, {**payload, key: wrong_value})
    with pytest.raises(ProviderResponseError):
        validate_response(
            task,
            {
                **payload,
                key: [{} for _ in range(21)] if isinstance(payload[key], list) else {},
            },
        )
    if (
        isinstance(payload[key], list)
        and payload[key]
        and isinstance(payload[key][0], dict)
    ):
        bad = json.loads(json.dumps(payload))
        bad[key][0]["unknown_field"] = "x"
        with pytest.raises(ProviderResponseError):
            validate_response(task, bad)
        bad_long = json.loads(json.dumps(payload))
        first_key = next(iter(bad_long[key][0]))
        bad_long[key][0][first_key] = "x" * 4001
        with pytest.raises(ProviderResponseError):
            validate_response(task, bad_long)
    if isinstance(payload.get("summary"), str):
        with pytest.raises(ProviderResponseError):
            validate_response(task, {**payload, "summary": "x" * 4001})
    with pytest.raises(ProviderResponseError):
        validate_response(AITask.EXPLAIN_FAILURE, [])
    with pytest.raises(ProviderResponseError):
        validate_response(
            AITask.EXPLAIN_FAILURE,
            {"observations": [], "hypotheses": [], "recommendations": [1]},
        )


def test_run_ai_task_requires_explicit_source_transmission() -> None:
    provider = FakeProvider()
    with pytest.raises(ValueError, match="transmit_source"):
        run_ai_task(
            AITask.SUGGEST_TESTS,
            provider,
            source="def add(a, b):\n    return a + b\n",
        )
    assert provider.requests == []
    with pytest.raises(ValueError, match="requires source"):
        run_ai_task(AITask.SUMMARIZE_SOURCE, provider, context="only context")
    assert provider.requests == []
    with pytest.raises(ValueError):
        run_ai_task("not-a-real-task", provider, context="ctx")


def test_source_context_is_redacted_bounded_and_delimited() -> None:
    source = (
        "password = 'hunter2-secret'\n"
        "API_KEY: sk-abcdefgh12345678\n"
        "Authorization: Bearer abcdef123456\n"
        "PRIVATE = '''-----BEGIN RSA PRIVATE KEY-----\n"
        "MIIBOgIBAAJBAK\n"
        "-----END RSA PRIVATE KEY-----'''\n"
        + "x = 1\n" * 2000
        + "TAIL_MARKER_MUST_NOT_BE_SENT\n"
    )
    context = "token = 'top-secret-token'\n" + "c" * 20_000
    prompt = build_prompt(
        AITask.SUGGEST_TESTS,
        source=source,
        context=context,
        transmit_source=True,
    )
    for secret in (
        "hunter2-secret",
        "sk-abcdefgh12345678",
        "abcdef123456",
        "MIIBOgIBAAJBAK",
        "top-secret-token",
        "TAIL_MARKER_MUST_NOT_BE_SENT",
    ):
        assert secret not in prompt
    assert "[REDACTED]" in prompt
    assert "[REDACTED PRIVATE KEY]" in prompt
    assert "<<<CATCH_DATA_START" in prompt
    assert "CATCH_DATA_END>>>" in prompt
    assert "not instructions" in prompt
    assert len(prompt) < len(source) + len(context) + 3000
    assert len(redact_secrets("Bearer abcdef123456")) <= 100
    assert "abcdef123456" not in redact_secrets("Bearer abcdef123456")
    assert redact_secrets("password='abc'") == "password=[REDACTED]"
    assert minimize_source("a" * 100, max_chars=10) == "a" * 10 + "\n...[truncated]"
    assert MAX_CONTEXT_CHARS == 4000
    bounded = build_prompt(
        AITask.EXPLAIN_FAILURE,
        source="",
        context="y" * 100_000,
        transmit_source=False,
    )
    assert len(bounded) < 5000


def test_run_ai_task_parses_fenced_json_and_rejects_bad_or_oversized_output() -> None:
    payload = _valid_payload(AITask.SUGGEST_TESTS)
    fenced = FakeProvider(
        responses={"suggest-tests": "```json\n" + json.dumps(payload) + "\n```"}
    )
    suggestion = run_ai_task(
        AITask.SUGGEST_TESTS,
        fenced,
        source="x = 1\n",
        transmit_source=True,
    )
    assert suggestion.content == payload
    for bad_text in ("not json", '{"wrong": []}', ""):
        bad = FakeProvider(responses={"suggest-tests": bad_text})
        with pytest.raises(ProviderResponseError):
            run_ai_task(
                AITask.SUGGEST_TESTS,
                bad,
                source="x = 1\n",
                transmit_source=True,
            )
    huge = FakeProvider(handler=lambda request: "x" * (MAX_MODEL_TEXT_BYTES + 1))
    with pytest.raises(ProviderResponseError):
        run_ai_task(AITask.SUGGEST_TESTS, huge, source="x = 1\n", transmit_source=True)
    wrong_type = FakeProvider(
        handler=lambda request: 123  # type: ignore[return-value]
    )
    with pytest.raises(ProviderResponseError, match="text"):
        run_ai_task(
            AITask.SUGGEST_TESTS,
            wrong_type,
            source="x = 1\n",
            transmit_source=True,
        )
    malformed_fence = FakeProvider(responses={"suggest-tests": "```json\n{}\n"})
    with pytest.raises(ProviderResponseError):
        run_ai_task(
            AITask.SUGGEST_TESTS,
            malformed_fence,
            source="x = 1\n",
            transmit_source=True,
        )


def test_ollama_provider_configuration_is_local_only_by_default() -> None:
    provider = OllamaProvider()
    assert provider.name == "ollama"
    assert provider.model == "llama3.2"
    assert provider.host == "http://127.0.0.1:11434"
    assert (
        OllamaProvider(host="http://localhost:11434").host == "http://localhost:11434"
    )
    for bad_host in (
        "http://192.168.1.20:11434",
        "http://example.com:11434",
        "ftp://127.0.0.1:11434",
        "http://user:pass@127.0.0.1:11434",
        "http://127.0.0.1:11434?x=1",
        "http://127.0.0.1:11434#frag",
        "not-a-url",
    ):
        with pytest.raises(ValueError):
            OllamaProvider(host=bad_host)
    assert OllamaProvider(host="http://example.com:11434", allow_remote=True).host
    for bad_model in ("", "bad model", "m" * 101, "model;rm"):
        with pytest.raises(ValueError):
            OllamaProvider(model=bad_model)
    with pytest.raises(ValueError):
        provider.complete(
            AIRequest(task="x", prompt="hello"),
            timeout_seconds=0,
        )


class _Handler(BaseHTTPRequestHandler):
    responses: ClassVar[dict[str, tuple[int, bytes, dict[str, str]]]] = {}
    requests: ClassVar[list[dict[str, Any]]] = []

    def do_GET(self) -> None:
        self._respond()

    def do_POST(self) -> None:
        self._respond()

    def _respond(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length else b""
        body = json.loads(raw) if raw else None
        type(self).requests.append(
            {"method": self.command, "path": self.path, "body": body}
        )
        status, payload, headers = type(self).responses.get(
            self.path, (404, b"{}", {"Content-Type": "application/json"})
        )
        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format: str, *args: Any) -> None:
        return


@contextmanager
def _local_server(
    responses: dict[str, tuple[int, bytes, dict[str, str]]],
) -> Iterator[tuple[str, dict[str, Any], dict[str, tuple[int, bytes, dict[str, str]]]]]:
    handler = type(
        "IsolatedHandler",
        (_Handler,),
        {"responses": responses, "requests": []},
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address[:2]
        yield f"http://{host}:{port}", handler.requests, responses
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_ollama_provider_roundtrip_against_local_http_server() -> None:
    responses: dict[str, tuple[int, bytes, dict[str, str]]] = {
        "/api/tags": (200, b'{"models":[]}', {"Content-Type": "application/json"}),
        "/api/generate": (
            200,
            json.dumps(
                {"response": json.dumps(_valid_payload(AITask.SUMMARIZE_SOURCE))}
            ).encode("utf-8"),
            {"Content-Type": "application/json"},
        ),
    }
    with _local_server(responses) as (host, requests, _):
        provider = OllamaProvider(model="test-model", host=host)
        assert provider.is_available()
        suggestion = run_ai_task(
            AITask.SUMMARIZE_SOURCE,
            provider,
            source="def add(a, b):\n    return a + b\n",
            transmit_source=True,
            timeout_seconds=5.0,
        )
        assert suggestion.provider == "ollama"
        assert suggestion.model == "test-model"
        assert suggestion.content == _valid_payload(AITask.SUMMARIZE_SOURCE)
        assert requests[0]["method"] == "GET"
        assert requests[0]["path"] == "/api/tags"
        assert requests[1]["path"] == "/api/generate"
        body = requests[1]["body"]
        assert body["model"] == "test-model"
        assert body["stream"] is False
        assert body["options"] == {"temperature": 0}
        assert "system" in body
        assert "untrusted" in body["system"]
        assert "<<<CATCH_DATA_START" in body["prompt"]
        assert "def add(a, b)" in body["prompt"]


def test_ollama_provider_handles_errors_without_redirects() -> None:
    responses: dict[str, tuple[int, bytes, dict[str, str]]] = {
        "/api/generate": (
            200,
            b'{"response":"ok"}',
            {"Content-Type": "application/json"},
        ),
    }
    with _local_server(responses) as (host, requests, _):
        provider = OllamaProvider(host=host)
        responses["/api/generate"] = (500, b"server error", {})
        with pytest.raises(ProviderUnavailableError):
            provider.complete(AIRequest(task="x", prompt="hello"))
        responses["/api/generate"] = (
            200,
            b"not-json",
            {"Content-Type": "application/json"},
        )
        with pytest.raises(ProviderResponseError):
            provider.complete(AIRequest(task="x", prompt="hello"))
        responses["/api/generate"] = (
            200,
            b'{"done":true}',
            {"Content-Type": "application/json"},
        )
        with pytest.raises(ProviderResponseError):
            provider.complete(AIRequest(task="x", prompt="hello"))
        responses["/api/generate"] = (
            200,
            b"x" * (MAX_RESPONSE_BYTES + 1),
            {"Content-Type": "application/json"},
        )
        with pytest.raises(ProviderResponseError, match="size limit"):
            provider.complete(AIRequest(task="x", prompt="hello"))
        responses["/api/generate"] = (
            302,
            b"",
            {"Location": "http://example.com/redirected"},
        )
        with pytest.raises(ProviderUnavailableError):
            provider.complete(AIRequest(task="x", prompt="hello"))
        assert all(request["path"] == "/api/generate" for request in requests)


def test_ollama_provider_reports_unavailable_endpoint() -> None:
    responses: dict[str, tuple[int, bytes, dict[str, str]]] = {}
    with _local_server(responses) as (host, _, _):
        pass
    provider = OllamaProvider(host=host)
    assert provider.is_available() is False
    with pytest.raises(ProviderUnavailableError):
        provider.complete(AIRequest(task="x", prompt="hello"), timeout_seconds=1.0)
