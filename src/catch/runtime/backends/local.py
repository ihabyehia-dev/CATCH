import os
import subprocess
import tempfile
import time
from pathlib import Path
from threading import Thread
from typing import BinaryIO

from catch.runtime.backends._support import (
    controlled_environment,
    terminate_process_tree,
)
from catch.runtime.enums import ExecutionOutcome
from catch.runtime.models import ExecutionRequest, ExecutionResult


class _OutputCapture:
    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.data = bytearray()
        self.truncated = False

    def read(self, stream: BinaryIO) -> None:
        with stream:
            while chunk := stream.read(4096):
                remaining = max(0, self.limit - len(self.data))
                self.data.extend(chunk[:remaining])
                if len(chunk) > remaining:
                    self.truncated = True

    def text(self) -> str:
        return self.data.decode("utf-8", errors="replace")


class LocalBackend:
    def __init__(self, *, docker_environment: bool = False) -> None:
        self.docker_environment = docker_environment

    @property
    def name(self) -> str:
        return "local"

    def is_available(self) -> bool:
        return True

    def execute(self, request: ExecutionRequest) -> ExecutionResult:
        start = time.monotonic()

        if not request.trusted_local:
            return ExecutionResult(
                outcome=ExecutionOutcome.POLICY_VIOLATION,
                stderr="Local execution requires explicit trust.",
                backend=self.name,
            )

        if not request.root.is_dir():
            return ExecutionResult(
                outcome=ExecutionOutcome.INFRASTRUCTURE_FAILURE,
                stderr="Invalid execution directory.",
                backend=self.name,
            )

        environment_overrides = {"PYTHONIOENCODING": "utf-8"}
        if request.snapshot_source:
            # Snapshot imports must resolve to the mutated source even when
            # audited pytest test selection is not enabled.
            environment_overrides["PYTHONPATH"] = str(request.root / "src")
        if request.isolated_pytest:
            # Only CATCH's audited literal pytest mode may request this
            # restricted environment; no inherited pytest plugins or options.
            environment_overrides.update(
                {
                    "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
                    "PYTHONDONTWRITEBYTECODE": "1",
                    "PYTHONPATH": str(request.root / "src"),
                }
            )
        if request.argv[:2] == ("go", "test"):
            # A trusted local Go run must not download modules or toolchains.
            # The default sanitized environment intentionally has no HOME.
            environment_overrides.update(
                {
                    "GOPROXY": "off",
                    "GOSUMDB": "off",
                    "GOTOOLCHAIN": "local",
                    "GOCACHE": str(
                        Path(tempfile.gettempdir()) / "catch-go-build-cache"
                    ),
                    "GOMODCACHE": str(
                        Path(tempfile.gettempdir()) / "catch-go-module-cache"
                    ),
                }
            )
        environment = controlled_environment(
            docker=self.docker_environment,
            overrides=environment_overrides,
        )

        try:
            process = subprocess.Popen(
                request.argv,
                cwd=request.root,
                shell=False,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=os.name != "nt",
            )
        except (OSError, ValueError) as exc:
            return ExecutionResult(
                outcome=ExecutionOutcome.INFRASTRUCTURE_FAILURE,
                stderr=str(exc),
                backend=self.name,
            )

        assert process.stdout is not None
        assert process.stderr is not None

        limit = request.budget.max_output_bytes
        stdout = _OutputCapture(limit // 2)
        stderr = _OutputCapture(limit - limit // 2)

        readers = (
            Thread(
                target=stdout.read,
                args=(process.stdout,),
                daemon=True,
            ),
            Thread(
                target=stderr.read,
                args=(process.stderr,),
                daemon=True,
            ),
        )

        for reader in readers:
            reader.start()

        try:
            process.wait(timeout=request.budget.timeout_seconds)
            outcome = (
                ExecutionOutcome.SUCCESS
                if process.returncode == 0
                else ExecutionOutcome.FAILED
            )
        except subprocess.TimeoutExpired:
            terminate_process_tree(process)
            outcome = ExecutionOutcome.TIMEOUT

        for reader in readers:
            reader.join(timeout=1.0)

        if any(reader.is_alive() for reader in readers):
            return ExecutionResult(
                outcome=ExecutionOutcome.INFRASTRUCTURE_FAILURE,
                stderr="Output streams did not close.",
                backend=self.name,
                duration_seconds=time.monotonic() - start,
            )

        return ExecutionResult(
            outcome=outcome,
            exit_code=process.returncode,
            stdout=stdout.text(),
            stderr=stderr.text(),
            duration_seconds=time.monotonic() - start,
            backend=self.name,
            output_truncated=stdout.truncated or stderr.truncated,
        )
