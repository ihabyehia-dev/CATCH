"""Safe, atomic writing and optional Runtime validation for Forge output."""

from __future__ import annotations

import contextlib
import errno
import os
import secrets
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from catch._winfs import (
    close_handle,
    is_reparse_stat,
    open_pinned_directory,
    probe_directory_identity,
)
from catch.forge.generator import ForgeError, _safe_module_path
from catch.forge.models import GeneratedModule
from catch.lens.discovery import validate_root
from catch.runtime.backends.base import ExecutionBackend
from catch.runtime.models import ExecutionBudget
from catch.testing.pytest_adapter import run_pytest

_POSIX = os.name == "posix"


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


def _is_link(info: os.stat_result) -> bool:
    return is_reparse_stat(info)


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

        try:
            info = current.lstat()
        except FileNotFoundError:
            info = None
        except OSError as exc:
            raise ForgeError(
                "Unsafe generated-test destination (unreadable path)"
            ) from exc

        if info is not None and _is_link(info):
            return "blocked"

        if is_last:
            if info is not None:
                return "collision" if stat.S_ISREG(info.st_mode) else "blocked"
            return "new"

        if info is not None:
            if not stat.S_ISDIR(info.st_mode):
                return "blocked"
            try:
                if not current.resolve(strict=True).is_relative_to(resolved):
                    return "blocked"
            except (OSError, RuntimeError, ValueError):
                return "blocked"

    return "new"


def _same_file(first: os.stat_result, second: os.stat_result) -> bool:
    return (first.st_dev, first.st_ino) == (second.st_dev, second.st_ino)


def _random_name(prefix: str, suffix: str) -> str:
    return f"{prefix}{secrets.token_hex(12)}{suffix}"


def _posix_flags(flags: int) -> int:
    return flags | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)


class _PosixDestination:
    """Directory-fd pinned destination writer for POSIX platforms."""

    def __init__(self, root: Path, relative: str) -> None:
        self.root = root
        parts = relative.split("/")
        self.parent_parts = parts[:-1]
        self.target_name = parts[-1]
        flags = _posix_flags(os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            current = os.open(root, flags)
        except OSError as exc:
            raise ForgeError("Generated-test destination is unavailable") from exc
        try:
            opened_root = os.fstat(current)
            self._root_identity = (opened_root.st_dev, opened_root.st_ino)
            for part in self.parent_parts:
                child = self._open_or_create_directory(current, part)
                os.close(current)
                current = child
        except BaseException:
            os.close(current)
            raise
        self.parent_fd = current

    @staticmethod
    def _open_or_create_directory(parent_fd: int, part: str) -> int:
        flags = _posix_flags(os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            return os.open(part, flags, dir_fd=parent_fd)
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise ForgeError(
                "Unsafe generated-test destination (link or non-directory)"
            ) from exc
        try:
            os.mkdir(part, 0o755, dir_fd=parent_fd)
        except FileExistsError:
            pass
        except OSError as exc:
            raise ForgeError("Generated-test directory could not be created") from exc
        try:
            return os.open(part, flags, dir_fd=parent_fd)
        except OSError as exc:
            raise ForgeError(
                "Unsafe generated-test destination (link or non-directory)"
            ) from exc

    def path_matches_pinned(self) -> bool:
        try:
            root_info = self.root.lstat()
        except OSError:
            return False
        if (
            not stat.S_ISDIR(root_info.st_mode)
            or _is_link(root_info)
            or (root_info.st_dev, root_info.st_ino) != self._root_identity
        ):
            return False
        current = self.root
        for part in self.parent_parts:
            current = current / part
            try:
                info = current.lstat()
            except OSError:
                return False
            if not stat.S_ISDIR(info.st_mode) or _is_link(info):
                return False
        try:
            pinned = os.fstat(self.parent_fd)
            final = current.lstat()
        except OSError:
            return False
        return stat.S_ISDIR(final.st_mode) and _same_file(final, pinned)

    def target_lstat(self) -> os.stat_result | None:
        try:
            return os.stat(
                self.target_name,
                dir_fd=self.parent_fd,
                follow_symlinks=False,
            )
        except FileNotFoundError:
            return None

    def create_temp(self) -> tuple[int, str]:
        flags = _posix_flags(os.O_WRONLY | os.O_CREAT | os.O_EXCL)
        for _ in range(32):
            name = _random_name(".catch-forge-", ".tmp")
            try:
                descriptor = os.open(name, flags, 0o600, dir_fd=self.parent_fd)
            except FileExistsError:
                continue
            return descriptor, name
        raise OSError(errno.EEXIST, "Could not allocate a temporary file")

    def link_temp(self, source: str, target: str) -> None:
        os.link(
            source,
            target,
            src_dir_fd=self.parent_fd,
            dst_dir_fd=self.parent_fd,
            follow_symlinks=False,
        )

    def replace_temp(self, source: str, target: str) -> None:
        os.replace(
            source,
            target,
            src_dir_fd=self.parent_fd,
            dst_dir_fd=self.parent_fd,
        )

    def link_backup(
        self,
        target: str,
        backup: str,
        expected: os.stat_result,
    ) -> None:
        os.link(
            target,
            backup,
            src_dir_fd=self.parent_fd,
            dst_dir_fd=self.parent_fd,
            follow_symlinks=False,
        )
        try:
            backup_stat = os.stat(
                backup,
                dir_fd=self.parent_fd,
                follow_symlinks=False,
            )
            if (
                _is_link(backup_stat)
                or not stat.S_ISREG(backup_stat.st_mode)
                or not _same_file(backup_stat, expected)
            ):
                raise OSError(errno.EIO, "Backup identity mismatch")
        except OSError:
            with contextlib.suppress(OSError):
                os.unlink(backup, dir_fd=self.parent_fd)
            raise

    def restore_backup(self, backup: str, target: str) -> None:
        os.replace(
            backup,
            target,
            src_dir_fd=self.parent_fd,
            dst_dir_fd=self.parent_fd,
        )

    def unlink(self, name: str) -> None:
        os.unlink(name, dir_fd=self.parent_fd)

    def fsync_parent(self) -> None:
        try:
            os.fsync(self.parent_fd)
        except OSError as exc:
            unsupported = {
                errno.EBADF,
                errno.EINVAL,
                errno.EROFS,
                getattr(errno, "ENOTSUP", errno.EINVAL),
                getattr(errno, "EOPNOTSUPP", errno.EINVAL),
            }
            if exc.errno not in unsupported:
                raise

    def close(self) -> None:
        os.close(self.parent_fd)


class _WindowsDestination:
    """Pinned directory-handle destination writer for Windows platforms."""

    def __init__(self, root: Path, relative: str) -> None:
        self.root = root
        parts = relative.split("/")
        self.parent_parts = parts[:-1]
        self.target_name = parts[-1]
        self._handles: list[int] = []
        self._pinned: list[tuple[Path, tuple[int, int, int]]] = []
        try:
            current = root
            self._pin(current)
            for part in self.parent_parts:
                current = current / part
                try:
                    self._pin(current)
                except FileNotFoundError:
                    try:
                        os.mkdir(current)
                    except FileExistsError:
                        pass
                    except OSError as exc:
                        raise ForgeError(
                            "Generated-test directory could not be created"
                        ) from exc
                    try:
                        self._pin(current)
                    except OSError as exc:
                        raise ForgeError(
                            "Unsafe generated-test destination (link or non-directory)"
                        ) from exc
        except BaseException:
            self.close()
            raise
        self.parent_path = current

    def _pin(self, path: Path) -> None:
        try:
            handle, identity = open_pinned_directory(path)
        except FileNotFoundError:
            raise
        except NotADirectoryError as exc:
            raise ForgeError(
                "Unsafe generated-test destination (link or non-directory)"
            ) from exc
        except OSError as exc:
            if exc.errno == errno.ENOENT:
                raise FileNotFoundError(exc.errno, str(exc), str(path)) from exc
            if exc.errno == errno.ELOOP:
                raise ForgeError(
                    "Unsafe generated-test destination (link or reparse point)"
                ) from exc
            raise ForgeError(
                "Unsafe generated-test destination (link or non-directory)"
            ) from exc
        self._handles.append(handle)
        self._pinned.append((path, identity))

    def _path(self, name: str) -> Path:
        return self.parent_path / name

    def path_matches_pinned(self) -> bool:
        try:
            return all(
                probe_directory_identity(path) == expected
                for path, expected in self._pinned
            )
        except OSError:
            return False

    def target_lstat(self) -> os.stat_result | None:
        try:
            return os.lstat(self._path(self.target_name))
        except FileNotFoundError:
            return None

    def create_temp(self) -> tuple[int, str]:
        flags = (
            os.O_WRONLY
            | os.O_CREAT
            | os.O_EXCL
            | getattr(os, "O_BINARY", 0)
            | getattr(os, "O_NOINHERIT", 0)
        )
        for _ in range(32):
            name = _random_name(".catch-forge-", ".tmp")
            try:
                descriptor = os.open(self._path(name), flags, 0o600)
            except FileExistsError:
                continue
            return descriptor, name
        raise OSError(errno.EEXIST, "Could not allocate a temporary file")

    def link_temp(self, source: str, target: str) -> None:
        os.link(str(self._path(source)), str(self._path(target)))

    def replace_temp(self, source: str, target: str) -> None:
        os.replace(str(self._path(source)), str(self._path(target)))

    def link_backup(
        self,
        target: str,
        backup: str,
        expected: os.stat_result,
    ) -> None:
        os.link(str(self._path(target)), str(self._path(backup)))
        try:
            backup_stat = os.lstat(self._path(backup))
            if (
                _is_link(backup_stat)
                or not stat.S_ISREG(backup_stat.st_mode)
                or not _same_file(backup_stat, expected)
            ):
                raise OSError(errno.EIO, "Backup identity mismatch")
        except OSError:
            with contextlib.suppress(OSError):
                os.unlink(self._path(backup))
            raise

    def restore_backup(self, backup: str, target: str) -> None:
        os.replace(str(self._path(backup)), str(self._path(target)))

    def unlink(self, name: str) -> None:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(self._path(name))

    def fsync_parent(self) -> None:
        return

    def close(self) -> None:
        for handle in reversed(self._handles):
            close_handle(handle)
        self._handles.clear()


def _open_destination(resolved: Path, relative: str) -> Any:
    if _POSIX:
        return _PosixDestination(resolved, relative)
    if os.name == "nt":
        return _WindowsDestination(resolved, relative)
    raise ForgeError("Generated-test destination is not supported on this platform")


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

    destination = _open_destination(resolved, relative)
    temporary: str | None = None
    backup: str | None = None
    guard: str | None = None
    created = False
    preserve_backup = False
    try:
        if not destination.path_matches_pinned():
            raise ForgeError("Generated-test destination changed during validation")

        existing = destination.target_lstat()
        if existing is not None:
            if _is_link(existing) or not stat.S_ISREG(existing.st_mode):
                raise ForgeError(
                    "Unsafe generated-test destination (link or non-directory)"
                )
            if not overwrite:
                raise ForgeError(
                    "Generated-test destination already exists (use overwrite)"
                )

        try:
            descriptor, temporary = destination.create_temp()
        except OSError as exc:
            raise ForgeError("Generated tests could not be written") from exc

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
                written_stat = os.fstat(stream.fileno())
        except OSError as exc:
            raise ForgeError("Generated tests could not be written") from exc

        if not destination.path_matches_pinned():
            raise ForgeError("Generated-test destination changed during write")

        if overwrite:
            if existing is not None:
                candidate = _random_name(".catch-forge-backup-", ".tmp")
                # Record the randomly allocated name *before* creating its link.
                # Otherwise a failure between link and verification leaks a backup.
                backup = candidate
                try:
                    destination.link_backup(
                        destination.target_name,
                        candidate,
                        existing,
                    )
                except OSError as exc:
                    raise ForgeError(
                        "Generated-test destination could not be safely replaced"
                    ) from exc

            # Do not commit based solely on an identity observed prior to
            # writing or backing up the temporary file. In particular, a
            # concurrent creator must not be silently overwritten when the
            # destination was initially absent.
            try:
                current_existing = destination.target_lstat()
            except OSError as exc:
                raise ForgeError(
                    "Generated-test destination could not be safely verified"
                ) from exc
            if (existing is None) != (current_existing is None) or (
                existing is not None
                and current_existing is not None
                and (
                    _is_link(current_existing)
                    or not stat.S_ISREG(current_existing.st_mode)
                    or not _same_file(current_existing, existing)
                )
            ):
                raise ForgeError("Generated-test destination changed during write")
            if not destination.path_matches_pinned():
                raise ForgeError("Generated-test destination changed during write")
            # Retain a hard link to our staged inode until verification and
            # rollback finish. Otherwise its inode number could be recycled
            # after a competing unlink/recreate, defeating st_dev/st_ino checks.
            guard = _random_name(".catch-forge-guard-", ".tmp")
            try:
                destination.link_temp(temporary, guard)
                destination.replace_temp(temporary, destination.target_name)
            except OSError as exc:
                raise ForgeError("Generated tests could not be written") from exc
            temporary = None
            created = True
        else:
            try:
                destination.link_temp(temporary, destination.target_name)
            except FileExistsError as exc:
                raise ForgeError(
                    "Generated-test destination already exists (use overwrite)"
                ) from exc
            except OSError as exc:
                raise ForgeError("Generated tests could not be written") from exc
            created = True

        if not destination.path_matches_pinned():
            raise ForgeError("Generated-test destination changed during write")

        try:
            target_stat = destination.target_lstat()
        except OSError as exc:
            raise ForgeError("Unable to verify written generated test") from exc

        if target_stat is None:
            raise ForgeError("Unable to verify written generated test")
        if _is_link(target_stat) or not stat.S_ISREG(target_stat.st_mode):
            raise ForgeError("Generated test is not a regular file after writing")
        if not _same_file(target_stat, written_stat):
            raise ForgeError("Generated test changed while writing")

        try:
            destination.fsync_parent()
        except OSError as exc:
            raise ForgeError("Generated tests could not be written") from exc

        return WriteOutcome(
            path=relative,
            written=True,
            collision=status == "collision",
            replaced=status == "collision",
        )
    except ForgeError:
        if created:
            try:
                current = destination.target_lstat()
            except OSError:
                current = None
            # A failed post-commit check must NEVER restore a backup over a
            # third party's replacement. Keep the backup for manual recovery
            # when ownership of the destination cannot be established.
            owns_target = (
                current is not None
                and not _is_link(current)
                and stat.S_ISREG(current.st_mode)
                and _same_file(current, written_stat)
                and destination.path_matches_pinned()
            )
            if backup is not None:
                if owns_target:
                    try:
                        destination.restore_backup(backup, destination.target_name)
                    except OSError:
                        preserve_backup = True
                    else:
                        backup = None
                else:
                    preserve_backup = True
            elif owns_target:
                with contextlib.suppress(OSError):
                    destination.unlink(destination.target_name)
        raise
    except OSError as exc:
        raise ForgeError("Generated tests could not be written") from exc
    finally:
        if guard is not None:
            with contextlib.suppress(OSError):
                destination.unlink(guard)
        if temporary is not None:
            with contextlib.suppress(OSError):
                destination.unlink(temporary)
        if backup is not None and not preserve_backup:
            with contextlib.suppress(OSError):
                destination.unlink(backup)
        destination.close()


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
