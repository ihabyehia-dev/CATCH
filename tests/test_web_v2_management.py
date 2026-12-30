"""Regression tests for the CATCH Web V2 project lifecycle.

Uses isolated temporary data and a fake analyzer; it never invokes Docker.
"""

import io
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from catch.web import app as server


def archive(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for path, data in files.items():
            z.writestr(path, data)
    return buffer.getvalue()


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "WORKSPACE", tmp_path)
    monkeypatch.setattr(server, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(server, "JOBS_DIR", tmp_path / "jobs")

    def analyze(source: Path):
        files = [
            str(p.relative_to(source)).replace("\\", "/") for p in source.rglob("*.py")
        ]
        return {
            "files": [{"path": p} for p in sorted(files)],
            "diagnostics": [],
            "statistics": {},
        }

    monkeypatch.setattr(server, "analyze_project", analyze)
    with TestClient(server.app) as test_client:
        yield test_client
    server.PROJECTS.clear()
    server.REPORTS.clear()
    server.JOBS.clear()


def new_project(client):
    response = client.post(
        "/api/analyze",
        files={
            "file": ("code.zip", archive({"demo.py": "print(1)"}), "application/zip")
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["project_id"]


def test_upload_persists_after_restart(client):
    pid = new_project(client)
    assert client.get("/api/projects").json()["projects"][0]["file_count"] == 1
    server.PROJECTS.clear()
    server.REPORTS.clear()
    server.load_existing()
    assert client.get("/api/reports/" + pid).json()["files"][0]["path"] == "demo.py"


def test_zip_path_traversal_rejected(client):
    response = client.post(
        "/api/analyze",
        files={
            "file": ("unsafe.zip", archive({"../escape.py": "x=1"}), "application/zip")
        },
    )
    assert response.status_code == 400
    assert list(server.PROJECTS_DIR.iterdir()) == []


def test_merge_keeps_existing_and_invalidates_jobs(client):
    pid = new_project(client)
    jid = "e" * 32
    server.JOBS[jid] = {"job_id": jid, "project_id": pid, "status": "completed"}
    server.save_json(server.JOBS_DIR / (jid + ".json"), server.JOBS[jid])
    response = client.post(
        "/api/projects/" + pid + "/files",
        files={
            "file": (
                "extra.zip",
                archive({"test_new.py": "def test_one(): assert True"}),
                "application/zip",
            )
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["deleted_jobs"] == 1
    assert sorted(
        f["path"] for f in client.get("/api/reports/" + pid).json()["files"]
    ) == ["demo.py", "test_new.py"]
    assert client.get("/api/jobs").json()["jobs"] == []


def test_invalid_merge_preserves_source_and_reports(client):
    pid = new_project(client)
    before = client.get("/api/reports/" + pid).json()
    response = client.post(
        "/api/projects/" + pid + "/files",
        files={
            "file": (
                "invalid.zip",
                archive({"../../evil.py": "x=1"}),
                "application/zip",
            )
        },
    )
    assert response.status_code == 400
    assert client.get("/api/reports/" + pid).json() == before
    assert (server.PROJECTS_DIR / pid / "source" / "demo.py").read_text() == "print(1)"


def test_clear_results_preserves_source(client):
    pid = new_project(client)
    jid = "f" * 32
    server.JOBS[jid] = {"job_id": jid, "project_id": pid, "status": "completed"}
    server.save_json(server.JOBS_DIR / (jid + ".json"), server.JOBS[jid])
    response = client.delete("/api/projects/" + pid + "/results")
    assert response.status_code == 200
    assert response.json()["deleted_jobs"] == 1
    assert not (server.JOBS_DIR / (jid + ".json")).exists()
    assert (server.PROJECTS_DIR / pid / "source" / "demo.py").exists()


def test_delete_project_removes_jobs_and_source(client):
    pid = new_project(client)
    response = client.delete("/api/projects/" + pid)
    assert response.status_code == 200
    assert not (server.PROJECTS_DIR / pid).exists()
    assert client.get("/api/projects").json()["projects"] == []


def test_queued_jobs_block_deletion(client):
    pid = new_project(client)
    server.JOBS["g" * 32] = {"job_id": "g" * 32, "project_id": pid, "status": "queued"}
    assert client.delete("/api/projects/" + pid).status_code == 409
    assert (server.PROJECTS_DIR / pid).exists()


def test_updating_project_must_block_deletion_and_clear(client):
    pid = new_project(client)
    server.PROJECTS[pid]["updating"] = True
    assert client.delete("/api/projects/" + pid).status_code == 409
    assert client.delete("/api/projects/" + pid + "/results").status_code == 409


def test_project_rename_persists(client):
    pid = new_project(client)
    response = client.patch("/api/projects/" + pid, json={"name": "My Python service"})
    assert response.status_code == 200, response.text
    assert response.json()["name"] == "My Python service"
    server.PROJECTS.clear()
    server.REPORTS.clear()
    server.load_existing()
    assert client.get("/api/projects/" + pid).json()["name"] == "My Python service"


def test_name_validation(client):
    pid = new_project(client)
    assert client.patch("/api/projects/" + pid, json={"name": " "}).status_code == 400
    assert (
        client.patch("/api/projects/" + pid, json={"name": "A" * 101}).status_code
        == 400
    )
    assert (
        client.patch("/api/projects/" + pid, json={"name": "a\nb"}).status_code == 400
    )


def test_actual_file_tree(client):
    pid = new_project(client)
    tree = client.get("/api/projects/" + pid + "/files")
    assert tree.status_code == 200, tree.text
    assert tree.json()["files"] == [{"path": "demo.py", "size_bytes": len("print(1)")}]


def test_single_python_upload_updates_source(client):
    pid = new_project(client)
    response = client.post(
        "/api/projects/" + pid + "/files",
        files={
            "file": (
                "test_more.py",
                b"def test_more():\n assert True\n",
                "text/x-python",
            )
        },
    )
    assert response.status_code == 200, response.text
    assert len(client.get("/api/projects/" + pid + "/files").json()["files"]) == 2
    assert client.get("/api/projects/" + pid).json()["file_count"] == 2


def test_delete_file_updates_analysis(client):
    pid = new_project(client)
    response = client.delete("/api/projects/" + pid + "/files/demo.py")
    assert response.status_code == 200, response.text
    assert client.get("/api/projects/" + pid + "/files").json()["files"] == []
    assert client.get("/api/reports/" + pid).json()["files"] == []


def test_file_traversal_rejected(client):
    pid = new_project(client)
    response = client.delete(
        "/api/projects/" + pid + "/files/../project.json", follow_redirects=False
    )
    assert response.status_code in (400, 404)
    assert (server.PROJECTS_DIR / pid / "project.json").exists()
    assert (server.PROJECTS_DIR / pid / "source" / "demo.py").exists()


def test_analyzer_failure_preserves_original_source(client, monkeypatch):
    pid = new_project(client)
    original = server.analyze_project

    def failing(path):
        if (path / "test_new.py").exists():
            raise ValueError("Analysis failed intentionally")
        return original(path)

    monkeypatch.setattr(server, "analyze_project", failing)
    response = client.post(
        "/api/projects/" + pid + "/files",
        files={"file": ("test_new.py", b"print(2)", "text/plain")},
    )
    assert response.status_code == 400
    assert client.get("/api/projects/" + pid + "/files").json()["files"] == [
        {"path": "demo.py", "size_bytes": 8}
    ]


def test_commit_failure_rolls_back_source_metadata(client, monkeypatch):
    pid = new_project(client)
    old_json = client.get("/api/reports/" + pid).json()
    orig_replace = server.os.replace

    def break_metadata(src, dest):
        if str(src).endswith("new-project.json"):
            raise OSError("Simulated filesystem failure")
        return orig_replace(src, dest)

    monkeypatch.setattr(server.os, "replace", break_metadata)
    with pytest.raises(OSError, match="Simulated"):
        client.post(
            "/api/projects/" + pid + "/files",
            files={"file": ("test_new.py", b"print(2)", "text/plain")},
        )
    assert client.get("/api/reports/" + pid).json() == old_json
    assert (server.PROJECTS_DIR / pid / "source" / "demo.py").exists()
    assert not (server.PROJECTS_DIR / pid / "source" / "test_new.py").exists()


def test_reports_escape_html_and_serialize_junit(client):
    pid = new_project(client)
    jid = "a" * 32
    record = {
        "job_id": jid,
        "project_id": pid,
        "status": "completed",
        "report": {
            "report_complete": True,
            "counts": {"passed": 0, "failed": 1},
            "tests": [
                {
                    "nodeid": "<script>alert(1)</script>",
                    "outcome": "failed",
                    "duration_seconds": 0.1,
                    "message": "<img onerror=alert(1)>",
                }
            ],
        },
    }
    server.JOBS[jid] = record
    html = client.get("/api/jobs/" + jid + "/report.html")
    assert html.status_code == 200
    assert "<script>" not in html.text
    assert "&lt;script&gt;" in html.text
    assert "<img" not in html.text
    assert "&lt;img" in html.text
    junit = client.get("/api/jobs/" + jid + "/junit.xml")
    assert junit.status_code == 200
    assert b"<testsuite " in junit.content
    assert b'failures="1"' in junit.content


def test_csv_formula_injection_escaped(client):
    pid = new_project(client)
    jid = "b" * 32
    server.JOBS[jid] = {
        "job_id": jid,
        "project_id": pid,
        "status": "completed",
        "report": {
            "report_complete": True,
            "tests": [
                {
                    "nodeid": '=HYPERLINK("bad")',
                    "outcome": "passed",
                    "duration_seconds": 0,
                    "message": "ok",
                }
            ],
        },
    }
    r = client.get("/api/jobs/" + jid + "/report.csv")
    assert r.status_code == 200
    assert "'=HYPERLINK" in r.text


class DirectExecutor:
    def submit(self, f, *args, **kwargs):
        f(*args, **kwargs)


class PausedExecutor:
    def submit(self, f, *args, **kwargs):
        return None


class FakeEngineReport:
    def __init__(self, kind):
        self.kind = kind
        self.report_complete = True
        self.error = ""
        self.baseline_ok = True

    def to_dict(self):
        return (
            {
                "framework": self.kind,
                "report_complete": True,
                "percent": 72.5,
                "files": [],
            }
            if self.kind == "coverage"
            else {
                "score": 80.0,
                "counts": {"killed": 4, "survived": 1},
                "baseline": {"ok": True},
                "results": [],
            }
        )


def test_real_engine_coverage_path_is_wired_without_running_host_code(
    client, monkeypatch
):
    pid = new_project(client)
    monkeypatch.setattr(server, "EXECUTOR", DirectExecutor())
    observed = []

    def fake_coverage(backend, source, **kw):
        observed.append((backend.name, str(source), kw["trusted_local"]))
        return FakeEngineReport("coverage")

    monkeypatch.setattr(server, "run_coverage", fake_coverage)
    response = client.post("/api/projects/" + pid + "/coverage")
    assert response.status_code == 202
    jid = response.json()["job_id"]
    job = client.get("/api/jobs/" + jid).json()
    assert job["status"] == "completed"
    assert job["kind"] == "coverage"
    assert job["report"]["percent"] == 72.5
    assert observed == [("docker", str(server.PROJECTS_DIR / pid / "source"), False)]


def test_mutation_engine_is_wired_with_bounded_budgets(client, monkeypatch):
    pid = new_project(client)
    monkeypatch.setattr(server, "EXECUTOR", DirectExecutor())
    observed = []

    def fake_mutation(backend, source, **kw):
        observed.append(kw)
        return FakeEngineReport("mutation")

    monkeypatch.setattr(server, "run_mutation", fake_mutation)
    response = client.post(
        "/api/projects/" + pid + "/mutations",
        json={"max_mutants": 4, "max_per_file": 2, "timeout_seconds": 12},
    )
    assert response.status_code == 202
    job = client.get("/api/jobs/" + response.json()["job_id"]).json()
    assert job["status"] == "completed"
    assert job["report"]["score"] == 80.0
    assert observed[0]["max_mutants"] == 4
    assert observed[0]["workers"] == 1
    assert observed[0]["trusted_local"] is False
    assert (
        client.post(
            "/api/projects/" + pid + "/mutations", json={"max_mutants": 10000}
        ).status_code
        == 422
    )


def test_selected_test_paths_validated(client, monkeypatch):
    pid = new_project(client)
    assert (
        client.post(
            "/api/projects/" + pid + "/run",
            json={"nodeids": ["../../secret.py::test_x"]},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/projects/" + pid + "/run", json={"nodeids": ["missing.py::test_x"]}
        ).status_code
        == 400
    )
    monkeypatch.setattr(server, "EXECUTOR", PausedExecutor())
    response = client.post(
        "/api/projects/" + pid + "/run",
        json={"nodeids": ["demo.py::test_example"], "marker": "slow and not network"},
    )
    assert response.status_code == 202
    job = client.get("/api/jobs/" + response.json()["job_id"]).json()
    assert job["args"][-1] == "demo.py::test_example"
    assert "slow and not network" in job["args"]


def test_cancelled_queued_job_cannot_execute(client, monkeypatch):
    pid = new_project(client)
    monkeypatch.setattr(server, "EXECUTOR", PausedExecutor())
    result = client.post("/api/projects/" + pid + "/run")
    jid = result.json()["job_id"]
    assert client.post("/api/jobs/" + jid + "/cancel").json()["status"] == "cancelled"
    server.execute_job(jid, pid)  # Must return without starting Docker.
    assert client.get("/api/jobs/" + jid).json()["status"] == "cancelled"
    assert (
        client.get("/api/projects/" + pid + "/history").json()["jobs"][0]["kind"]
        == "pytest"
    )


def test_ai_requires_explicit_consent_and_real_report(client):
    pid = new_project(client)
    assert (
        client.post(
            "/api/projects/" + pid + "/ai/explain", json={"consent": False}
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/projects/" + pid + "/ai/explain", json={"consent": True}
        ).status_code
        == 409
    )


def test_source_revision_tracks_actual_content_and_survives_restart(client):
    pid = new_project(client)
    original = client.get("/api/projects/" + pid).json()["source_sha256"]
    assert len(original) == 64
    assert original == server.tree_revision(server.PROJECTS_DIR / pid / "source")
    response = client.post(
        "/api/projects/" + pid + "/files",
        files={"file": ("more.py", b"x = 7\n", "text/x-python")},
    )
    assert response.status_code == 200, response.text
    updated = client.get("/api/projects/" + pid).json()["source_sha256"]
    assert updated != original
    server.PROJECTS.clear()
    server.REPORTS.clear()
    server.load_existing()
    assert client.get("/api/projects/" + pid).json()["source_sha256"] == updated


def test_rename_file_updates_source_and_invalidate_jobs(client):
    pid = new_project(client)
    jid = "a" * 32
    server.JOBS[jid] = {"job_id": jid, "project_id": pid, "status": "completed"}
    server.save_json(server.JOBS_DIR / (jid + ".json"), server.JOBS[jid])
    response = client.patch(
        "/api/projects/" + pid + "/files",
        json={"source": "demo.py", "destination": "package/renamed.py"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["deleted_jobs"] == 1
    assert client.get("/api/projects/" + pid + "/files").json()["files"] == [
        {"path": "package/renamed.py", "size_bytes": len("print(1)")}
    ]
    assert not (server.PROJECTS_DIR / pid / "source" / "demo.py").exists()
    assert not (server.JOBS_DIR / (jid + ".json")).exists()


def test_rename_file_conflict_rolls_back(client):
    pid = new_project(client)
    response = client.post(
        "/api/projects/" + pid + "/files",
        files={"file": ("other.py", b"print(2)", "text/x-python")},
    )
    assert response.status_code == 200, response.text
    before = client.get("/api/projects/" + pid).json()["source_sha256"]
    response = client.patch(
        "/api/projects/" + pid + "/files",
        json={"source": "demo.py", "destination": "other.py"},
    )
    assert response.status_code == 409
    assert client.get("/api/projects/" + pid).json()["source_sha256"] == before
    assert (server.PROJECTS_DIR / pid / "source" / "demo.py").exists()


@pytest.mark.parametrize(
    "unsafe",
    [
        "nested/CON.py",
        "nested/NUL.txt",
        "nested/foo:bar.py",
        "nested/trailing. ",
    ],
)
def test_zip_rejects_unsafe_windows_paths(client, unsafe):
    result = client.post(
        "/api/analyze",
        files={"file": ("unsafe.zip", archive({unsafe: "x=1"}), "application/zip")},
    )
    assert result.status_code == 400, result.text
    assert client.get("/api/projects").json()["projects"] == []


def test_selected_test_nodes_are_after_option_terminator(client, monkeypatch):
    pid = new_project(client)
    monkeypatch.setattr(server, "EXECUTOR", PausedExecutor())
    response = client.post(
        "/api/projects/" + pid + "/files",
        files={
            "file": ("--malicious.py", b"def test_x(): assert True", "text/x-python")
        },
    )
    assert response.status_code == 200, response.text
    result = client.post(
        "/api/projects/" + pid + "/run",
        json={"nodeids": ["--malicious.py::test_x"], "marker": "slow"},
    )
    assert result.status_code == 202, result.text
    args = client.get("/api/jobs/" + result.json()["job_id"]).json()["args"]
    assert args == [
        "-q",
        "-p",
        "no:cacheprovider",
        "-m",
        "slow",
        "--",
        "--malicious.py::test_x",
    ]


def test_project_capacity_counts_pending_uploads(client):
    with server.LOCK:
        server.CREATING_PROJECTS.update(
            "p" + str(i) for i in range(server.MAX_PROJECTS)
        )
    try:
        result = client.post(
            "/api/analyze",
            files={
                "file": ("extra.zip", archive({"test.py": "x=1"}), "application/zip")
            },
        )
        assert result.status_code == 409
        assert client.get("/api/projects").json()["projects"] == []
    finally:
        server.CREATING_PROJECTS.clear()


def test_non_pytest_job_cannot_be_exported_as_junit_csv_html(client):
    pid = new_project(client)
    jid = "b" * 32
    server.JOBS[jid] = {
        "job_id": jid,
        "project_id": pid,
        "status": "completed",
        "kind": "mutation",
        "report": {"report_complete": True, "tests": []},
    }
    for extension in ("report.html", "report.csv", "junit.xml"):
        assert client.get("/api/jobs/" + jid + "/" + extension).status_code == 409


def test_batch_upload_adds_multiple_files_and_updates_analysis(client):
    pid = new_project(client)
    response = client.post(
        "/api/projects/" + pid + "/files/batch",
        files=[
            (
                "files",
                ("package/helpers.py", b"def add(a,b): return a+b", "text/x-python"),
            ),
            (
                "files",
                (
                    "tests/test_helpers.py",
                    b"def test_add(): assert 1+1 == 2",
                    "text/x-python",
                ),
            ),
        ],
    )
    assert response.status_code == 200, response.text
    listed = client.get("/api/projects/" + pid + "/files").json()["files"]
    assert {row["path"] for row in listed} == {
        "demo.py",
        "package/helpers.py",
        "tests/test_helpers.py",
    }
    assert client.get("/api/projects/" + pid).json()["file_count"] == 3


def test_invalid_batch_rejects_all_files_without_mutating_project(client):
    pid = new_project(client)
    before = client.get("/api/projects/" + pid).json()["source_sha256"]
    response = client.post(
        "/api/projects/" + pid + "/files/batch",
        files=[
            ("files", ("okay.py", b"x=1", "text/x-python")),
            ("files", ("folder/CON.py", b"x=2", "text/x-python")),
        ],
    )
    assert response.status_code == 400
    assert client.get("/api/projects/" + pid).json()["source_sha256"] == before
    assert client.get("/api/projects/" + pid + "/files").json()["files"] == [
        {"path": "demo.py", "size_bytes": len("print(1)")}
    ]


def test_duplicate_batch_names_fail_closed(client):
    pid = new_project(client)
    response = client.post(
        "/api/projects/" + pid + "/files/batch",
        files=[
            ("files", ("EXTRA.py", b"x=1", "text/x-python")),
            ("files", ("extra.py", b"x=2", "text/x-python")),
        ],
    )
    assert response.status_code == 400
    assert client.get("/api/projects/" + pid + "/files").json()["files"] == [
        {"path": "demo.py", "size_bytes": len("print(1)")}
    ]
