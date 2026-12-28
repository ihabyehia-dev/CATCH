import contextlib
import os
import signal
import subprocess
import sys
from collections.abc import Mapping

_ALLOWED_ENVIRONMENT = frozenset(
    {
        "PATH",
        "SYSTEMROOT",
        "WINDIR",
        "COMSPEC",
        "PATHEXT",
        "TEMP",
        "TMP",
        "TMPDIR",
        "LANG",
        "LC_ALL",
        "DOCKER_HOST",
        "DOCKER_CONTEXT",
        "DOCKER_CONFIG",
    }
)


def _validate_environment_overrides(
    overrides: Mapping[str, object] | None,
) -> dict[str, str]:
    if overrides is None:
        return {}
    result: dict[str, str] = {}
    for key, value in overrides.items():
        if (
            not isinstance(key, str)
            or not key
            or "=" in key
            or "\x00" in key
            or not isinstance(value, str)
            or "\x00" in value
        ):
            raise ValueError("Invalid environment override")
        result[key] = value
    return result


def controlled_environment(
    *,
    docker: bool = False,
    overrides: Mapping[str, object] | None = None,
    environ: Mapping[str, object] | None = None,
    case_insensitive: bool | None = None,
) -> dict[str, str]:
    """Return a minimal inherited environment plus explicit overrides.

    Windows environment names are case-insensitive: inherited keys are
    normalized and deduplicated, and explicit overrides replace any logical
    key regardless of spelling. POSIX keys remain case-sensitive. Secret-like
    inherited variables are never selected because only an explicit allowlist
    is inherited.
    """
    source = os.environ if environ is None else environ
    if case_insensitive is None:
        case_insensitive = os.name == "nt"
    environment: dict[str, str] = {}
    for key in sorted(source):
        value = source[key]
        if not isinstance(value, str):
            continue
        upper = key.upper()
        if not docker and upper.startswith("DOCKER_"):
            continue
        if case_insensitive:
            if upper not in _ALLOWED_ENVIRONMENT and not (
                os.name == "nt" and not docker and upper == "USERNAME"
            ):
                continue
            # Prefer the canonical uppercase spelling for deterministic output,
            # without ever emitting two keys that Windows treats as identical.
            if upper in environment and key != upper:
                continue
            environment[upper] = value
        else:
            if key not in _ALLOWED_ENVIRONMENT:
                continue
            environment[key] = value
    for key, value in _validate_environment_overrides(overrides).items():
        if case_insensitive:
            upper = key.upper()
            for existing in [name for name in environment if name.upper() == upper]:
                del environment[existing]
        environment[key] = value
    return environment


def terminate_process_tree(
    process: subprocess.Popen[bytes],
) -> None:
    if sys.platform == "win32":
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                check=False,
            )
    else:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)

    if process.poll() is None:
        process.kill()

    process.wait(timeout=10)
