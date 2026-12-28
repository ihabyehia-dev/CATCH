import subprocess
import tarfile
from pathlib import Path
from tempfile import TemporaryFile
from unittest.mock import Mock

import pytest

from catch.runtime.backends._snapshot import workspace_snapshot
from catch.runtime.backends.docker import DockerBackend
from catch.runtime.backends.local import LocalBackend
from catch.runtime.enums import ExecutionOutcome
from catch.runtime.models import ExecutionBudget, ExecutionRequest, ExecutionResult


@pytest.fixture
def backend() -> DockerBackend:
    instance = DockerBackend()

    if not instance.is_available():
        pytest.skip("Docker engine unavailable")

    engine = subprocess.run(
        ["docker", "info", "--format", "{{.OSType}}"],
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )
    if engine.stdout.strip() != "linux":
        pytest.skip("Linux containers required")

    return instance


def _request(
    root: Path,
    *,
    budget: ExecutionBudget | None = None,
) -> ExecutionRequest:
    return ExecutionRequest(
        root=root,
        argv=("python", "-c", "print('hello')"),
        budget=budget or ExecutionBudget(),
    )


def _mock_lifecycle(
    monkeypatch: pytest.MonkeyPatch,
    *,
    volume_create_code: int = 0,
    container_present: bool = False,
    volume_present: bool = False,
    preparation_error: Exception | None = None,
    initialization_error: Exception | None = None,
    execution_result: ExecutionResult | None = None,
) -> tuple[DockerBackend, list[tuple[str, ...]]]:
    instance = DockerBackend()
    monkeypatch.setattr(instance, "is_available", lambda: True)

    commands: list[tuple[str, ...]] = []

    def fake_docker(*args, **kwargs):
        commands.append(args)

        if args[:2] == ("volume", "create"):
            return Mock(returncode=volume_create_code, stderr="")

        if args[:2] == ("container", "inspect"):
            if container_present:
                return Mock(returncode=0, stderr="")
            return Mock(returncode=1, stderr="No such object")

        if args[:2] == ("volume", "inspect"):
            if volume_present:
                return Mock(returncode=0, stderr="")
            return Mock(returncode=1, stderr="No such volume")

        if args[:2] in (("rm", "-f"), ("volume", "rm")):
            return Mock(returncode=0, stderr="")

        raise AssertionError(f"Unexpected Docker command: {args}")

    def fake_initialize(volume, container):
        commands.append(("initialize", volume, container))
        if initialization_error is not None:
            raise initialization_error

    def fake_prepare(volume, container, archive):
        commands.append(("prepare", volume, container))

        if preparation_error is not None:
            raise preparation_error

    def fake_run(request, volume, container):
        commands.append(("execute", volume, container))

        if execution_result is not None:
            return execution_result

        return ExecutionResult(
            outcome=ExecutionOutcome.SUCCESS,
            exit_code=0,
            backend="docker",
            stdout="hello\n",
        )

    monkeypatch.setattr(instance, "_docker", fake_docker)
    monkeypatch.setattr(instance, "_initialize_volume", fake_initialize)
    monkeypatch.setattr(instance, "_prepare_volume", fake_prepare)
    monkeypatch.setattr(instance, "_run_container", fake_run)

    return instance, commands


def test_docker_image_policy() -> None:
    with pytest.raises(ValueError):
        DockerBackend(image="unknown-image")


def test_docker_command_uses_explicit_utf8_replacement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    class Completed:
        returncode = 0
        stdout = "\ufffd"
        stderr = ""

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured["kwargs"] = kwargs
        return Completed()

    monkeypatch.setattr("catch.runtime.backends.docker.subprocess.run", fake_run)

    result = DockerBackend()._docker("version")

    assert result.stdout == "\ufffd"
    kwargs = captured["kwargs"]
    assert isinstance(kwargs, dict)
    assert kwargs["text"] is True
    assert kwargs["encoding"] == "utf-8"
    assert kwargs["errors"] == "replace"


def test_docker_initialization_failure_decodes_invalid_bytes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_run(command, **kwargs):
        return subprocess.CompletedProcess(command, 1, b"", b"\xffbroken")

    monkeypatch.setattr("catch.runtime.backends.docker.subprocess.run", fake_run)

    with pytest.raises(RuntimeError) as excinfo:
        DockerBackend()._initialize_volume("volume", "container")

    assert "\ufffdbroken" in str(excinfo.value)


def test_docker_preparation_failure_decodes_invalid_bytes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_run(command, **kwargs):
        return subprocess.CompletedProcess(command, 1, b"", b"\x80failed")

    monkeypatch.setattr("catch.runtime.backends.docker.subprocess.run", fake_run)

    with TemporaryFile() as archive, pytest.raises(RuntimeError) as excinfo:
        DockerBackend()._prepare_volume("volume", "container", archive)

    assert "\ufffdfailed" in str(excinfo.value)


def test_docker_execution(
    backend: DockerBackend,
    tmp_path: Path,
) -> None:
    result = backend.execute(_request(tmp_path))

    assert result.outcome == ExecutionOutcome.SUCCESS
    assert result.stdout.strip() == "hello"
    assert result.backend == "docker"


def test_docker_non_root(
    backend: DockerBackend,
    tmp_path: Path,
) -> None:
    request = ExecutionRequest(
        root=tmp_path,
        argv=("python", "-c", "import os; print(os.getuid())"),
    )

    result = backend.execute(request)

    assert result.outcome == ExecutionOutcome.SUCCESS
    assert result.stdout.strip() == "65532"


def test_docker_read_only_workspace(
    backend: DockerBackend,
    tmp_path: Path,
) -> None:
    request = ExecutionRequest(
        root=tmp_path,
        argv=("python", "-c", "open('/workspace/test.txt', 'w')"),
    )

    result = backend.execute(request)

    assert result.outcome == ExecutionOutcome.FAILED
    assert not (tmp_path / "test.txt").exists()


def test_docker_timeout(
    backend: DockerBackend,
    tmp_path: Path,
) -> None:
    request = ExecutionRequest(
        root=tmp_path,
        argv=("python", "-c", "import time; time.sleep(30)"),
        budget=ExecutionBudget(timeout_seconds=5),
    )

    result = backend.execute(request)

    assert result.outcome == ExecutionOutcome.TIMEOUT


def test_docker_network_isolation(
    backend: DockerBackend,
    tmp_path: Path,
) -> None:
    request = ExecutionRequest(
        root=tmp_path,
        argv=(
            "python",
            "-c",
            "import socket; print(sorted(socket.if_nameindex()))",
        ),
    )

    result = backend.execute(request)

    assert result.outcome == ExecutionOutcome.SUCCESS
    assert result.stdout.strip() == "[(1, 'lo')]"


def test_docker_reads_snapshot_without_mutating_source(
    backend: DockerBackend,
    tmp_path: Path,
) -> None:
    source = tmp_path / "input.txt"
    source.write_text("snapshot-data", encoding="utf-8")

    request = ExecutionRequest(
        root=tmp_path,
        argv=(
            "python",
            "-c",
            "from pathlib import Path; print(Path('/workspace/input.txt').read_text())",
        ),
    )

    result = backend.execute(request)

    assert result.outcome == ExecutionOutcome.SUCCESS
    assert result.stdout.strip() == "snapshot-data"
    assert source.read_text(encoding="utf-8") == "snapshot-data"


def test_docker_volume_lifecycle(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    instance, commands = _mock_lifecycle(monkeypatch)
    result = instance.execute(_request(tmp_path))

    assert result.outcome == ExecutionOutcome.SUCCESS

    operations = [command[0] for command in commands]

    assert operations == [
        "volume",
        "initialize",
        "prepare",
        "execute",
        "rm",
        "container",
        "rm",
        "container",
        "rm",
        "container",
        "volume",
        "volume",
    ]

    assert commands[0][:2] == ("volume", "create")
    assert commands[-2][:2] == ("volume", "rm")
    assert commands[-1][:2] == ("volume", "inspect")


def test_docker_archive_permissions_and_contents(
    tmp_path: Path,
) -> None:
    source = tmp_path / "main.py"
    source.write_text("print('hello')", encoding="utf-8")

    with (
        workspace_snapshot(tmp_path) as snapshot,
        TemporaryFile(mode="w+b") as output,
    ):
        DockerBackend()._archive_snapshot(snapshot, output)
        output.seek(0)

        with tarfile.open(fileobj=output, mode="r") as archive:
            member = archive.getmember("main.py")

            assert member.uid == 65532
            assert member.gid == 65532
            assert member.mode == 0o644

            extracted = archive.extractfile(member)

            assert extracted is not None
            assert extracted.read() == b"print('hello')"


def test_docker_archive_excludes_secrets(
    tmp_path: Path,
) -> None:
    (tmp_path / "main.py").write_text("safe")
    (tmp_path / ".env").write_text("secret")

    with (
        workspace_snapshot(tmp_path) as snapshot,
        TemporaryFile(mode="w+b") as output,
    ):
        DockerBackend()._archive_snapshot(snapshot, output)
        output.seek(0)

        with tarfile.open(fileobj=output, mode="r") as archive:
            names = archive.getnames()

    assert "main.py" in names
    assert ".env" not in names


def test_docker_snapshot_failure_does_not_execute(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    instance, commands = _mock_lifecycle(monkeypatch)

    (tmp_path / "large.txt").write_bytes(b"x" * 100)

    result = instance.execute(
        _request(
            tmp_path,
            budget=ExecutionBudget(max_snapshot_bytes=10),
        )
    )

    assert result.outcome == ExecutionOutcome.INFRASTRUCTURE_FAILURE
    assert "size limit" in result.stderr
    assert commands == []


def test_docker_snapshot_entry_budget(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    instance, commands = _mock_lifecycle(monkeypatch)

    for index in range(3):
        (tmp_path / f"{index}.txt").touch()

    result = instance.execute(
        _request(
            tmp_path,
            budget=ExecutionBudget(max_snapshot_entries=2),
        )
    )

    assert result.outcome == ExecutionOutcome.INFRASTRUCTURE_FAILURE
    assert "entry limit" in result.stderr
    assert commands == []


def test_docker_volume_creation_failure(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    instance, commands = _mock_lifecycle(
        monkeypatch,
        volume_create_code=1,
    )

    result = instance.execute(_request(tmp_path))

    assert result.outcome == ExecutionOutcome.INFRASTRUCTURE_FAILURE
    assert not any(command[0] == "execute" for command in commands)


def test_docker_preparation_failure(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    instance, commands = _mock_lifecycle(
        monkeypatch,
        preparation_error=RuntimeError("Preparation rejected"),
    )

    result = instance.execute(_request(tmp_path))

    assert result.outcome == ExecutionOutcome.INFRASTRUCTURE_FAILURE
    assert not any(command[0] == "execute" for command in commands)
    assert any(command[:2] == ("volume", "rm") for command in commands)


def test_docker_preparation_timeout(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    instance, commands = _mock_lifecycle(
        monkeypatch,
        preparation_error=subprocess.TimeoutExpired(
            cmd="docker run",
            timeout=120,
        ),
    )

    result = instance.execute(_request(tmp_path))

    assert result.outcome == ExecutionOutcome.INFRASTRUCTURE_FAILURE
    assert not any(command[0] == "execute" for command in commands)
    assert any(command[:2] == ("rm", "-f") for command in commands)


def test_docker_cleanup_rejects_existing_container(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    instance, _ = _mock_lifecycle(
        monkeypatch,
        container_present=True,
    )

    result = instance.execute(_request(tmp_path))

    assert result.outcome == ExecutionOutcome.INFRASTRUCTURE_FAILURE
    assert "cleanup" in result.stderr.lower()


def test_docker_cleanup_rejects_existing_volume(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    instance, _ = _mock_lifecycle(
        monkeypatch,
        volume_present=True,
    )

    result = instance.execute(_request(tmp_path))

    assert result.outcome == ExecutionOutcome.INFRASTRUCTURE_FAILURE
    assert "cleanup" in result.stderr.lower()


def test_docker_preserves_execution_failure(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    instance, _ = _mock_lifecycle(
        monkeypatch,
        execution_result=ExecutionResult(
            outcome=ExecutionOutcome.FAILED,
            exit_code=1,
            backend="docker",
        ),
    )

    result = instance.execute(_request(tmp_path))

    assert result.outcome == ExecutionOutcome.FAILED


def test_docker_preserves_execution_timeout(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    instance, _ = _mock_lifecycle(
        monkeypatch,
        execution_result=ExecutionResult(
            outcome=ExecutionOutcome.TIMEOUT,
            backend="docker",
        ),
    )

    result = instance.execute(_request(tmp_path))

    assert result.outcome == ExecutionOutcome.TIMEOUT


def test_docker_execution_command_is_restricted(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    instance = DockerBackend()
    captured: list[tuple[str, ...]] = []

    def fake_execute(self, request):
        captured.append(request.argv)

        return ExecutionResult(
            outcome=ExecutionOutcome.SUCCESS,
            exit_code=0,
            backend="local",
        )

    monkeypatch.setattr(LocalBackend, "execute", fake_execute)

    result = instance._run_container(
        _request(tmp_path),
        "catch-workspace-test",
        "catch-execute-test",
    )

    assert result.outcome == ExecutionOutcome.SUCCESS
    assert len(captured) == 1

    command = captured[0]

    assert "--network=none" in command
    assert "--read-only" in command
    assert "--cap-drop=ALL" in command
    assert "--security-opt=no-new-privileges" in command
    assert "--user=65532:65532" in command
    assert "--pull=never" in command
    assert "--mount" in command

    assert (
        "type=volume,source=catch-workspace-test,target=/workspace,readonly"
    ) in command

    assert "type=bind" not in " ".join(command)


def test_docker_initialization_failure(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    instance, commands = _mock_lifecycle(
        monkeypatch, initialization_error=RuntimeError("Initialization rejected")
    )
    result = instance.execute(_request(tmp_path))
    assert result.outcome == ExecutionOutcome.INFRASTRUCTURE_FAILURE
    assert not any(command[0] in ("prepare", "execute") for command in commands)
    assert any(command[:2] == ("volume", "rm") for command in commands)
    assert sum(command[:2] == ("rm", "-f") for command in commands) == 1


def test_docker_initialization_command_is_restricted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = []

    def fake_run(command, **kwargs):
        captured.append(command)
        return Mock(returncode=0, stderr=b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    DockerBackend()._initialize_volume("catch-workspace-test", "catch-initialize-test")
    command = captured[0]
    assert "--user=0:0" in command
    assert "--cap-drop=ALL" in command
    assert "--cap-add=CHOWN" in command
    assert "--network=none" in command
    assert "--read-only" in command
    assert "--security-opt=no-new-privileges" in command
    assert "--pull=never" in command
    assert "type=volume,source=catch-workspace-test,target=/workspace" in command
    assert "type=bind" not in " ".join(command)


def test_docker_preparation_command_is_non_root(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = []

    def fake_run(command, **kwargs):
        captured.append(command)
        return Mock(returncode=0, stderr=b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    with TemporaryFile(mode="w+b") as archive:
        DockerBackend()._prepare_volume(
            "catch-workspace-test", "catch-prepare-test", archive
        )
    command = captured[0]
    assert "--user=65532:65532" in command
    assert "--cap-drop=ALL" in command
    assert "--cap-add=CHOWN" not in command
    assert "--network=none" in command
    assert "--read-only" in command
    assert "--security-opt=no-new-privileges" in command
    assert "type=volume,source=catch-workspace-test,target=/workspace" in command


def test_prepared_mutation_snapshot_avoids_second_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from catch.runtime.backends._snapshot import authorized_workspace_snapshot
    from catch.runtime.enums import ExecutionOutcome
    from catch.runtime.models import ExecutionBudget, ExecutionRequest, ExecutionResult

    backend = DockerBackend()
    monkeypatch.setattr(backend, "is_available", lambda: True)
    calls: list[Path] = []

    def execute_snapshot(request: ExecutionRequest, snapshot: Path) -> ExecutionResult:
        calls.append(snapshot)
        return ExecutionResult(outcome=ExecutionOutcome.SUCCESS, backend="docker")

    monkeypatch.setattr(backend, "_execute_snapshot", execute_snapshot)
    (tmp_path / "module.py").write_text("original")
    with authorized_workspace_snapshot(tmp_path) as (snapshot, capability):
        (snapshot / "module.py").write_text("mutant")
        request = ExecutionRequest(
            root=snapshot, argv=("python", "-V"), budget=ExecutionBudget()
        )
        result = backend._execute_prepared_snapshot(request, capability)
        assert result.outcome == ExecutionOutcome.SUCCESS
        assert calls == [snapshot.resolve()]
        assert (tmp_path / "module.py").read_text() == "original"
    assert not snapshot.exists()
    assert (
        backend._execute_prepared_snapshot(request, capability).outcome
        == ExecutionOutcome.POLICY_VIOLATION
    )


def test_prepared_snapshot_rejects_forged_and_unrelated_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from catch.runtime.backends._snapshot import (
        SnapshotCapability,
        authorized_workspace_snapshot,
    )
    from catch.runtime.enums import ExecutionOutcome
    from catch.runtime.models import ExecutionBudget, ExecutionRequest

    backend = DockerBackend()
    monkeypatch.setattr(backend, "is_available", lambda: True)
    with authorized_workspace_snapshot(tmp_path) as (snapshot, capability):
        for path, grant in (
            (snapshot, SnapshotCapability()),
            (tmp_path, capability),
            (snapshot / "subdir", capability),
        ):
            request = ExecutionRequest(
                root=path, argv=("python", "-V"), budget=ExecutionBudget()
            )
            result = backend._execute_prepared_snapshot(request, grant)
            assert result.outcome == ExecutionOutcome.POLICY_VIOLATION


def test_public_docker_execute_still_copies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from catch.runtime.enums import ExecutionOutcome
    from catch.runtime.models import ExecutionBudget, ExecutionRequest, ExecutionResult

    backend = DockerBackend()
    monkeypatch.setattr(backend, "is_available", lambda: True)
    snapshots: list[Path] = []

    def execute_snapshot(request: ExecutionRequest, snapshot: Path) -> ExecutionResult:
        snapshots.append(snapshot)
        assert snapshot != tmp_path.resolve()
        assert snapshot.is_dir()
        return ExecutionResult(outcome=ExecutionOutcome.SUCCESS, backend="docker")

    monkeypatch.setattr(backend, "_execute_snapshot", execute_snapshot)
    request = ExecutionRequest(
        root=tmp_path, argv=("python", "-V"), budget=ExecutionBudget()
    )
    result = backend.execute(request)
    assert result.outcome == ExecutionOutcome.SUCCESS
    assert len(snapshots) == 1
    assert not snapshots[0].exists()


def test_pytest_adapter_routes_only_live_capability(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from catch.runtime.backends._snapshot import authorized_workspace_snapshot
    from catch.runtime.enums import ExecutionOutcome
    from catch.runtime.models import ExecutionResult
    from catch.testing.pytest_adapter import run_pytest

    backend = DockerBackend()
    monkeypatch.setattr(backend, "is_available", lambda: True)
    observed: list[Path] = []

    def execute_snapshot(request: object, snapshot: Path) -> ExecutionResult:
        observed.append(snapshot)
        return ExecutionResult(outcome=ExecutionOutcome.FAILED, backend="docker")

    monkeypatch.setattr(backend, "_execute_snapshot", execute_snapshot)
    with authorized_workspace_snapshot(tmp_path) as (snapshot, capability):
        resolved_snapshot = snapshot.resolve()
        run_pytest(backend, snapshot, snapshot_capability=capability)
        assert observed == [resolved_snapshot]
    result = run_pytest(backend, snapshot, snapshot_capability=capability)
    assert result.execution.outcome == ExecutionOutcome.POLICY_VIOLATION
    assert observed == [resolved_snapshot]
