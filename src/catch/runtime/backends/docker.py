import shutil
import stat
import subprocess
import tarfile
import uuid
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryFile
from typing import IO

from catch.runtime.backends._snapshot import (
    SnapshotCapability,
    SnapshotError,
    is_authorized_snapshot,
    workspace_snapshot,
)
from catch.runtime.backends._support import controlled_environment
from catch.runtime.backends.local import LocalBackend
from catch.runtime.enums import ExecutionOutcome
from catch.runtime.models import ExecutionRequest, ExecutionResult

_IMAGE = "python:3.12-slim"
_PYTEST_IMAGE = "catch-pytest:3.12"
_NODE_IMAGE = "catch-node:22"
_GO_IMAGE = "catch-go:1.25"
_ALLOWED_IMAGES = frozenset((_IMAGE, _PYTEST_IMAGE, _NODE_IMAGE, _GO_IMAGE))
_DOCKER_TIMEOUT = 30
_PREPARATION_TIMEOUT = 120

_INITIALIZE_SCRIPT = "import os; os.chown('/workspace', 65532, 65532)"
_PREPARE_SCRIPT = (
    "import os, sys, tarfile; "
    "archive = tarfile.open(fileobj=sys.stdin.buffer, mode='r|'); "
    "archive.extractall('/workspace', filter='data'); "
    "toolchain = '/opt/catch/node_modules'; "
    "local = '/workspace/node_modules'; "
    "os.symlink(toolchain, local) if os.path.isdir(toolchain) "
    "and not os.path.lexists(local) else None"
)


class DockerBackend:
    def __init__(self, image: str = _IMAGE) -> None:
        if image not in _ALLOWED_IMAGES:
            raise ValueError("Docker image is not allowlisted")
        self.image = image

    @property
    def name(self) -> str:
        return "docker"

    def is_available(self) -> bool:
        if shutil.which("docker") is None:
            return False
        try:
            result = subprocess.run(
                ["docker", "info", "--format", "{{.ServerVersion}}"],
                capture_output=True,
                timeout=10,
                check=False,
                env=controlled_environment(docker=True),
            )
            return result.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    def _failure(self, message: str) -> ExecutionResult:
        return ExecutionResult(
            outcome=ExecutionOutcome.INFRASTRUCTURE_FAILURE,
            backend=self.name,
            stderr=message,
        )

    def _docker(
        self,
        *args: str,
        timeout: float = _DOCKER_TIMEOUT,
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["docker", *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            env=controlled_environment(docker=True),
        )

    def _archive_snapshot(
        self,
        snapshot: Path,
        output: IO[bytes],
    ) -> None:
        with tarfile.open(fileobj=output, mode="w") as archive:
            for path in sorted(snapshot.rglob("*")):
                if path.is_symlink() or not (path.is_file() or path.is_dir()):
                    continue
                relative = path.relative_to(snapshot)
                info = tarfile.TarInfo(relative.as_posix())
                source_stat = path.stat()
                info.uid = 65532
                info.gid = 65532
                info.uname = ""
                info.gname = ""
                info.mtime = 0
                if path.is_dir():
                    info.type = tarfile.DIRTYPE
                    info.mode = 0o755
                    archive.addfile(info)
                else:
                    info.type = tarfile.REGTYPE
                    info.size = source_stat.st_size
                    executable = stat.S_IMODE(source_stat.st_mode) & 0o111
                    info.mode = 0o644 | executable
                    with path.open("rb") as reader:
                        archive.addfile(info, reader)
        output.seek(0)

    def _initialize_volume(self, volume: str, container: str) -> None:
        command = [
            "docker",
            "run",
            "--name",
            container,
            "--pull=never",
            "--network=none",
            "--read-only",
            "--cap-drop=ALL",
            "--cap-add=CHOWN",
            "--security-opt=no-new-privileges",
            "--user=0:0",
            "--pids-limit",
            "64",
            "--memory",
            "512m",
            "--cpus",
            "1",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,nodev,size=64m",
            "--mount",
            f"type=volume,source={volume},target=/workspace",
            "--entrypoint",
            "python",
            self.image,
            "-c",
            _INITIALIZE_SCRIPT,
        ]
        completed = subprocess.run(
            command,
            capture_output=True,
            timeout=_PREPARATION_TIMEOUT,
            check=False,
            env=controlled_environment(docker=True),
        )
        if completed.returncode != 0:
            details = completed.stderr.decode("utf-8", errors="replace").strip()
            message = (
                "Docker workspace initialization failed "
                f"(exit code {completed.returncode})."
            )
            if details:
                message += f" {details[:2000]}"
            raise RuntimeError(message)

    def _prepare_volume(
        self,
        volume: str,
        container: str,
        archive: IO[bytes],
    ) -> None:
        command = [
            "docker",
            "run",
            "-i",
            "--name",
            container,
            "--pull=never",
            "--network=none",
            "--read-only",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--user=65532:65532",
            "--pids-limit",
            "64",
            "--memory",
            "512m",
            "--cpus",
            "1",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,nodev,size=64m",
            "--mount",
            f"type=volume,source={volume},target=/workspace",
            "--entrypoint",
            "python",
            self.image,
            "-c",
            _PREPARE_SCRIPT,
        ]
        completed = subprocess.run(
            command,
            stdin=archive,
            capture_output=True,
            timeout=_PREPARATION_TIMEOUT,
            check=False,
            env=controlled_environment(docker=True),
        )
        if completed.returncode != 0:
            details = completed.stderr.decode("utf-8", errors="replace").strip()
            message = (
                "Docker workspace preparation failed "
                f"(exit code {completed.returncode})."
            )
            if details:
                message += f" {details[:2000]}"
            raise RuntimeError(message)

    def _run_container(
        self,
        request: ExecutionRequest,
        volume: str,
        container: str,
    ) -> ExecutionResult:
        budget = request.budget
        command = (
            "docker",
            "run",
            "--name",
            container,
            "--pull=never",
            "--network=none",
            "--read-only",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--user=65532:65532",
            "--cpus",
            str(budget.cpu_limit),
            "--memory",
            str(budget.memory_bytes),
            "--memory-swap",
            str(budget.memory_bytes),
            "--pids-limit",
            str(budget.max_processes),
            "--tmpfs",
            (
                "/tmp:rw,noexec,nosuid,nodev,size=256m"
                if self.image in (_NODE_IMAGE, _GO_IMAGE)
                else "/tmp:rw,noexec,nosuid,nodev,size=64m"
            ),
            # Go must execute compiled test binaries. Its separate exec-enabled
            # scratch space is private to this one offline, restricted container.
            *(
                ["--tmpfs", "/build:rw,exec,nosuid,nodev,size=512m"]
                if self.image == _GO_IMAGE
                else []
            ),
            "--mount",
            f"type=volume,source={volume},target=/workspace,readonly",
            "--workdir",
            "/workspace",
            "--entrypoint",
            request.argv[0],
            self.image,
            *request.argv[1:],
        )
        host_request = ExecutionRequest(
            root=Path.cwd(),
            argv=command,
            budget=budget,
            trusted_local=True,
        )
        result = LocalBackend(docker_environment=True).execute(host_request)
        if result.exit_code in (125, 126, 127):
            return replace(
                result,
                outcome=ExecutionOutcome.INFRASTRUCTURE_FAILURE,
                backend=self.name,
            )
        return replace(result, backend=self.name)

    def _container_absent(self, name: str) -> bool:
        inspection = self._docker("container", "inspect", name)
        if inspection.returncode == 0:
            return False
        message = inspection.stderr.lower()
        return (
            inspection.returncode == 1
            and "no such" in message
            and ("container" in message or "object" in message)
        )

    def _volume_absent(self, name: str) -> bool:
        inspection = self._docker("volume", "inspect", name)
        if inspection.returncode == 0:
            return False
        message = inspection.stderr.lower()
        return inspection.returncode == 1 and "no such volume" in message

    def _cleanup(
        self,
        containers: list[str],
        volume: str | None,
    ) -> bool:
        confirmed = True
        for name in reversed(containers):
            try:
                self._docker("rm", "-f", name)
                if not self._container_absent(name):
                    confirmed = False
            except (OSError, subprocess.TimeoutExpired):
                confirmed = False
        if volume is not None:
            try:
                self._docker("volume", "rm", volume)
                if not self._volume_absent(volume):
                    confirmed = False
            except (OSError, subprocess.TimeoutExpired):
                confirmed = False
        return confirmed

    def _execute_snapshot(
        self,
        request: ExecutionRequest,
        snapshot: Path,
    ) -> ExecutionResult:
        identifier = uuid.uuid4().hex
        volume = f"catch-workspace-{identifier}"
        initialization = f"catch-initialize-{identifier}"
        preparation = f"catch-prepare-{identifier}"
        execution = f"catch-execute-{identifier}"
        attempted_containers: list[str] = []
        volume_attempted = False
        result: ExecutionResult | None = None
        try:
            with TemporaryFile(mode="w+b") as archive:
                self._archive_snapshot(snapshot, archive)
                volume_attempted = True
                created = self._docker("volume", "create", volume)
                if created.returncode != 0:
                    raise RuntimeError("Docker volume creation failed.")
                attempted_containers.append(initialization)
                self._initialize_volume(volume, initialization)
                attempted_containers.append(preparation)
                self._prepare_volume(volume, preparation, archive)
            attempted_containers.append(execution)
            result = self._run_container(request, volume, execution)
        except (
            OSError,
            RuntimeError,
            ValueError,
            subprocess.TimeoutExpired,
            tarfile.TarError,
        ) as exc:
            result = self._failure(f"Docker execution infrastructure failed: {exc}")
        finally:
            cleanup_confirmed = self._cleanup(
                attempted_containers,
                volume if volume_attempted else None,
            )
        if not cleanup_confirmed:
            return self._failure(
                "Docker cleanup could not be confirmed. "
                "Inspect Docker for leftover CATCH containers or volumes."
            )
        assert result is not None
        return result

    def _execute_prepared_snapshot(
        self, request: ExecutionRequest, capability: SnapshotCapability
    ) -> ExecutionResult:
        """Execute an engine-owned, already isolated snapshot without recopying.

        Only the mutation engine's private snapshot workflow may call this.
        Public execute() continues to create and validate its own snapshot.
        """
        if not self.is_available():
            return ExecutionResult(
                outcome=ExecutionOutcome.BACKEND_UNAVAILABLE,
                backend=self.name,
                stderr="Docker engine unavailable.",
            )
        if not is_authorized_snapshot(capability, request.root):
            return ExecutionResult(
                outcome=ExecutionOutcome.POLICY_VIOLATION,
                backend=self.name,
                stderr="Unauthorized or expired prepared snapshot.",
            )
        return self._execute_snapshot(request, request.root.resolve())

    def execute(self, request: ExecutionRequest) -> ExecutionResult:
        if not self.is_available():
            return ExecutionResult(
                outcome=ExecutionOutcome.BACKEND_UNAVAILABLE,
                backend=self.name,
                stderr="Docker engine unavailable.",
            )
        root = request.root.resolve()
        if not root.is_dir():
            return ExecutionResult(
                outcome=ExecutionOutcome.POLICY_VIOLATION,
                backend=self.name,
                stderr="Invalid Docker workspace.",
            )
        try:
            with workspace_snapshot(
                root,
                max_bytes=request.budget.max_snapshot_bytes,
                max_entries=request.budget.max_snapshot_entries,
            ) as snapshot:
                return self._execute_snapshot(request, snapshot)
        except (SnapshotError, OSError) as exc:
            return self._failure(f"Workspace snapshot failed: {exc}")
