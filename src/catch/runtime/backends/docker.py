import shutil
import subprocess
import uuid
from dataclasses import replace
from pathlib import Path

from catch.runtime.backends.local import LocalBackend
from catch.runtime.enums import ExecutionOutcome
from catch.runtime.models import ExecutionRequest, ExecutionResult


class DockerBackend:
    def __init__(self, image: str = "python:3.12-slim") -> None:
        if image != "python:3.12-slim":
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
            )
            return result.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    def execute(self, request: ExecutionRequest) -> ExecutionResult:
        if not self.is_available():
            return ExecutionResult(
                outcome=ExecutionOutcome.BACKEND_UNAVAILABLE,
                backend=self.name,
                stderr="Docker engine unavailable.",
            )

        root = request.root.resolve()

        if not root.is_dir() or "," in str(root):
            return ExecutionResult(
                outcome=ExecutionOutcome.POLICY_VIOLATION,
                backend=self.name,
                stderr="Invalid Docker workspace.",
            )

        name = f"catch-{uuid.uuid4().hex}"
        budget = request.budget

        command = (
            "docker",
            "run",
            "--rm",
            "--name",
            name,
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
            "/tmp:rw,noexec,nosuid,nodev,size=64m",
            "--mount",
            f"type=bind,source={root},target=/workspace,readonly",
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

        result = LocalBackend().execute(host_request)

        try:
            subprocess.run(
                ["docker", "rm", "-f", name],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=15,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return replace(
                result,
                outcome=ExecutionOutcome.INFRASTRUCTURE_FAILURE,
                backend=self.name,
                stderr="Docker cleanup could not be confirmed.",
            )

        if result.exit_code in (125, 126, 127):
            return replace(
                result,
                outcome=ExecutionOutcome.INFRASTRUCTURE_FAILURE,
                backend=self.name,
            )

        return replace(result, backend=self.name)
