"""Safe, atomic writing and optional Runtime validation for Forge output."""

from __future__ import annotations

import os
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from catch.forge.generator import ForgeError, _safe_module_path
from catch.forge.models import GeneratedModule
from catch.lens.discovery import validate_root
from catch.runtime.backends.base import ExecutionBackend
from catch.runtime.models import ExecutionBudget
from catch.testing.pytest_adapter import run_pytest


@dataclass(frozen=True, slots=True)
class WriteOutcome:
    path: str
    written: bool
    collision: bool
    replaced: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "written": self.written,
            "collision": self.collision,
            "replaced": self.replaced,
        }


def destination_status(root: Path | str, destination: str) -> str:
    """Return 'new', 'collision', or 'blocked' without mutating the tree."""
    resolved = validate_root(root)
    relative = _safe_module_path(destination)

    if not relative.startswith("tests/"):
        raise ForgeError("Generated tests must be written under tests/")

    current = resolved
    parts = relative.split("/")

    for index, part in enumerate(parts):
        current = current / part
        is_last = index == len(parts) - 1

        if current.is_symlink():
            return "blocked"

        if is_last:
            if current.exists():
                return "collision" if current.is_file() else "blocked"
            return "new"

        if current.exists() and not current.is_dir():
            return "blocked"

        if current.exists() and not current.resolve().is_relative_to(resolved):
            return "blocked"

    return "new"


def write_generated(
    root: Path | str,
    generated: GeneratedModule,
    *,
    overwrite: bool = False,
) -> WriteOutcome:
    """Write generated tests under tests/ with collision protection."""
    resolved = validate_root(root)
    relative = _safe_module_path(generated.destination)

    if not relative.startswith("tests/"):
        raise ForgeError("Generated tests must be written under tests/")

    if not generated.syntax_valid:
        raise ForgeError("Refusing to write a module that failed syntax validation")

    status = destination_status(resolved, relative)

    if status == "blocked":
        raise ForgeError("Unsafe generated-test destination (link or non-directory)")

    if status == "collision" and not overwrite:
        raise ForgeError("Generated-test destination already exists (use overwrite)")

    target = resolved / relative
    parent = target.parent

    parent.mkdir(parents=True, exist_ok=True)

    for component in [parent, *parent.parents]:
        if not component.is_relative_to(resolved):
            break

        if component.is_symlink():
            raise ForgeError("Generated-test destination contains a symlink")

    descriptor, temporary = tempfile.mkstemp(
        prefix=".catch-forge-",
        suffix=".tmp",
        dir=parent,
    )

    try:
        with os.fdopen(
            descriptor,
            "w",
            encoding="utf-8",
            newline="\n",
        ) as stream:
            stream.write(generated.source_code)
            stream.flush()
            os.fsync(stream.fileno())

        if target.is_symlink():
            raise ForgeError("Refusing to replace a symlink destination")

        if overwrite:
            # Explicit replacement is permitted.
            os.replace(temporary, target)
        else:
            # Atomic no-clobber creation: fail if the target exists.
            os.link(temporary, target)

    except OSError as exc:
        raise ForgeError("Generated tests could not be written") from exc

    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)

    try:
        target_stat = target.lstat()

        if not stat.S_ISREG(target_stat.st_mode):
            raise ForgeError("Generated test is not a regular file after writing")

    except OSError as exc:
        raise ForgeError("Unable to verify written generated test") from exc

    return WriteOutcome(
        path=relative,
        written=True,
        collision=status == "collision",
        replaced=status == "collision",
    )


def validate_generated(
    backend: ExecutionBackend,
    root: Path | str,
    relative_paths: tuple[str, ...],
    *,
    trusted_local: bool = False,
    python_executable: str = "python",
    budget: ExecutionBudget | None = None,
    extra_args: tuple[str, ...] = ("-q",),
) -> dict[str, Any]:
    """Execute generated tests through Runtime and return structured results."""
    resolved = validate_root(root)

    if not relative_paths:
        raise ForgeError("No generated test paths supplied for validation")

    checked = tuple(_safe_module_path(path) for path in relative_paths)

    for path in checked:
        if destination_status(resolved, path) != "collision":
            raise ForgeError(f"Generated test does not exist: {path}")

    result = run_pytest(
        backend,
        resolved,
        args=(*extra_args, *checked),
        budget=budget,
        trusted_local=trusted_local,
        python_executable=python_executable,
    )

    payload = result.to_dict()
    payload["validated_files"] = list(checked)

    return payload
