class RuntimeExecutionError(Exception):
    pass


class BackendUnavailableError(RuntimeExecutionError):
    pass


class ExecutionPolicyError(RuntimeExecutionError):
    pass
