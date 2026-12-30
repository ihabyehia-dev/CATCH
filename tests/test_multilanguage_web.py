"""API integration tests for the additive framework execution endpoints."""

from __future__ import annotations

import io
import zipfile

import pytest
from fastapi.testclient import TestClient

from catch.web import app as server


def make_zip(mapping: dict[str, str]) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for path, content in mapping.items():
            archive.writestr(path, content)
    return output.getvalue()


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "WORKSPACE", tmp_path)
    monkeypatch.setattr(server, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(server, "JOBS_DIR", tmp_path / "jobs")
    monkeypatch.setattr(
        server,
        "analyze_project",
        lambda path: {"files": [], "statistics": {}, "diagnostics": []},
    )
    monkeypatch.setattr(server.EXECUTOR, "submit", lambda fn, *args: None)
    with TestClient(server.app) as app:
        yield app
    server.PROJECTS.clear()
    server.REPORTS.clear()
    server.JOBS.clear()


def make_js_project(client):
    response = client.post(
        "/api/analyze",
        files={
            "file": (
                "js.zip",
                make_zip(
                    {
                        "package.json": '{"devDependencies":{"jest":"30.0.5"}}',
                        "sum.test.js": "test('sum', () => expect(1+1).toBe(2));",
                    }
                ),
                "application/zip",
            )
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["project_id"]


def test_web_project_detects_framework_and_schedules_job(client):
    project = make_js_project(client)
    detected = client.get(f"/api/projects/{project}/frameworks")
    assert detected.status_code == 200
    assert detected.json()["frameworks"][0]["framework"] == "jest"
    queued = client.post(
        f"/api/projects/{project}/run-framework", json={"framework": "jest"}
    )
    assert queued.status_code == 202, queued.text
    job = server.JOBS[queued.json()["job_id"]]
    assert job["kind"] == "jest"
    assert job["backend"] == "docker"
    assert job["status"] == "queued"


def test_framework_not_in_project_rejected(client):
    project = make_js_project(client)
    assert (
        client.post(
            f"/api/projects/{project}/run-framework", json={"framework": "vitest"}
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/projects/{project}/run-framework", json={"framework": "cargo"}
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"/api/projects/{project}/run-framework", json={"framework": "../x"}
        ).status_code
        == 400
    )


def test_existing_pytest_route_remains_compatible(client):
    project = make_js_project(client)
    response = client.post(
        f"/api/projects/{project}/run-framework", json={"framework": "pytest"}
    )
    assert response.status_code == 202
    assert server.JOBS[response.json()["job_id"]]["kind"] == "pytest"


def test_dashboard_available_without_replacing_react(client):
    response = client.get("/multilanguage")
    assert response.status_code == 200
    assert "CATCH V4" in response.text
    assert "run-framework" in response.text
    assert (
        "No automatic dependency downloads" not in response.text
    )  # exact marketing avoided


def test_single_javascript_file_upload_allowed(client):
    project = make_js_project(client)
    response = client.post(
        f"/api/projects/{project}/files",
        files={
            "file": ("extra.test.js", b"test('other', () => {});", "text/javascript")
        },
    )
    assert response.status_code == 200, response.text
    assert (server.PROJECTS_DIR / project / "source" / "extra.test.js").exists()
