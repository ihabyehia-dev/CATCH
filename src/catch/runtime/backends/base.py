from typing import Protocol

from catch.runtime.models import ExecutionRequest, ExecutionResult


class ExecutionBackend(Protocol):
    @property
    def name(self) -> str: ...

    def is_available(self) -> bool: ...

    def execute(
        self,
        request: ExecutionRequest,
    ) -> ExecutionResult: ...
