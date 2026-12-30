"""CATCH AI V3 regression tests; network calls are simulated, never use Ollama."""

from __future__ import annotations

import io
import json
import urllib.request

from fastapi.testclient import TestClient

from catch.web import app as server


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()


def _fake_urlopen(data: dict):
    return FakeResponse(json.dumps(data).encode("utf-8"))


def test_model_list_excludes_unapproved_agent_alias():
    names = ["gpt-oss-agent:20b", "gpt-oss:20b", "qwen3-coder:30b", "llama3.2"]
    assert server._supported_ai_models(names) == ["qwen3-coder:30b", "gpt-oss:20b"]


def test_ollama_status_only_lists_supported_models(monkeypatch):
    def mocked_urlopen(*args, **kwargs):
        return _fake_urlopen(
            {
                "models": [
                    {"name": model}
                    for model in ["gpt-oss:20b", "gpt-oss-agent:20b", "qwen3-coder:30b"]
                ]
            }
        )

    monkeypatch.setattr(urllib.request, "urlopen", mocked_urlopen)
    with TestClient(server.app) as client:
        result = client.get("/api/ai/status")
    assert result.status_code == 200
    assert result.json()["models"] == ["qwen3-coder:30b", "gpt-oss:20b"]
    assert result.json()["ollama_running"] is True


def test_empty_visible_answer_is_retried_once(monkeypatch):
    async def status():
        return {"available": True, "ollama_running": True, "models": ["gpt-oss:20b"]}

    requests = []

    def mocked_urlopen(req, timeout):
        payload = json.loads(req.data)
        requests.append(payload)
        if len(requests) == 1:
            return _fake_urlopen(
                {
                    "message": {"content": "", "thinking": "more reasoning"},
                    "done_reason": "length",
                }
            )
        return _fake_urlopen(
            {
                "message": {"content": "## Root Causes\nROUND_HALF_EVEN"},
                "done_reason": "stop",
            }
        )

    monkeypatch.setattr(server, "ai_chat_status", status)
    monkeypatch.setattr(urllib.request, "urlopen", mocked_urlopen)
    with TestClient(server.app) as client:
        result = client.post(
            "/api/ai/chat",
            json={"model": "gpt-oss:20b", "message": "Explain Decimal rounding"},
        )
    assert result.status_code == 200, result.text
    assert "Root Causes" in result.json()["reply"]
    assert len(requests) == 2
    assert requests[0]["think"] == "low"
    assert requests[0]["options"]["num_predict"] == 3200
    assert requests[1]["options"]["num_predict"] == 4600


def test_unsupported_model_is_rejected_without_ollama_request(monkeypatch):
    async def status():
        return {"available": True, "ollama_running": True, "models": ["gpt-oss:20b"]}

    monkeypatch.setattr(server, "ai_chat_status", status)
    with TestClient(server.app) as client:
        result = client.post(
            "/api/ai/chat", json={"model": "gpt-oss-agent:20b", "message": "Hello"}
        )
    assert result.status_code == 400


def test_qwen_is_used_without_gpt_oss_thinking_setting(monkeypatch):
    async def status():
        return {
            "available": True,
            "ollama_running": True,
            "models": ["qwen3-coder:30b"],
        }

    sent = []

    def mocked_urlopen(req, timeout):
        sent.append(json.loads(req.data))
        return _fake_urlopen(
            {"message": {"content": "Qwen response"}, "done_reason": "stop"}
        )

    monkeypatch.setattr(server, "ai_chat_status", status)
    monkeypatch.setattr(urllib.request, "urlopen", mocked_urlopen)
    with TestClient(server.app) as client:
        result = client.post(
            "/api/ai/chat", json={"model": "qwen3-coder:30b", "message": "Hi"}
        )
    assert result.status_code == 200
    assert sent[0]["think"] is False
    assert result.json()["model"] == "qwen3-coder:30b"


def test_all_failures_are_in_single_bounded_context(tmp_path, monkeypatch):
    pid, jid = "a" * 32, "b" * 32
    projects_dir = tmp_path / "projects"
    source = projects_dir / pid / "source"
    source.mkdir(parents=True)
    (source / "ledger.py").write_text("from decimal import Decimal\n", encoding="utf-8")
    failures = [
        {
            "nodeid": f"test_ledger.py::test_bug_{index}",
            "outcome": "failed",
            "message": f"AssertionError: bug {index}",
        }
        for index in range(15)
    ]
    job = {
        "job_id": jid,
        "project_id": pid,
        "kind": "pytest",
        "status": "error",
        "report": {"tests": failures},
    }
    monkeypatch.setattr(server, "PROJECTS_DIR", projects_dir)
    monkeypatch.setattr(server, "PROJECTS", {pid: {"project_id": pid}})
    monkeypatch.setattr(server, "JOBS", {jid: job})
    output = server._debug_context(pid, jid, None)
    for index in range(15):
        assert f"test_bug_{index}" in output
    assert "ledger.py" in output
    assert len(output) < 25000
