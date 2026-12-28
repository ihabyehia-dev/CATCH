import os
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import BinaryIO

_EXCLUDED_NAMES = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".tox",
        ".nox",
        ".env",
        ".envrc",
        ".flaskenv",
        ".ssh",
        ".aws",
        ".docker",
        ".gnupg",
        ".kube",
        ".azure",
        ".gcloud",
        ".terraform.d",
        "node_modules",
        ".netrc",
        "_netrc",
        ".pypirc",
        ".npmrc",
        ".yarnrc.yml",
        ".git-credentials",
        ".pgpass",
        ".my.cnf",
        ".vault-token",
        ".dockercfg",
        ".htpasswd",
        ".s3cfg",
        "id_rsa",
        "id_dsa",
        "id_ecdsa",
        "id_ed25519",
        "credentials.json",
        "secrets.json",
        "secret.json",
        "service-account.json",
        "service_account.json",
        "application_default_credentials.json",
        "kubeconfig",
        "terraform.tfstate",
        "terraform.tfvars",
    }
)

_EXCLUDED_SUFFIXES = frozenset(
    {
        ".pem",
        ".key",
        ".p12",
        ".pfx",
        ".p8",
        ".ppk",
        ".jks",
        ".keystore",
        ".kdbx",
        ".pyc",
        ".pyo",
        ".tfstate",
        ".tfvars",
    }
)

_SECRET_NAME_MARKERS = ("credentials", "credential", "secrets", "secret")
_SECRET_NAME_PREFIXES = (
    "service-account",
    "service_account",
    "client_secret",
    "client-secret",
    "firebase-adminsdk",
    "application_default_credentials",
)
_SECRET_DATA_EXTENSIONS = frozenset(
    {
        "",
        "json",
        "yaml",
        "yml",
        "toml",
        "ini",
        "cfg",
        "conf",
        "txt",
        "xml",
        "properties",
        "csv",
        "tsv",
        "env",
        "bak",
        "backup",
        "old",
        "orig",
        "save",
        "tmp",
    }
)


class SnapshotError(RuntimeError):
    """Raised when a workspace snapshot cannot be created."""


def _credential_like_file_name(name: str) -> bool:
    """Conservatively match common credential filenames without hiding source."""
    lower = name.lower().lstrip(".")
    if not lower:
        return False
    stem, _, extension = lower.rpartition(".")
    if not stem:
        stem, extension = lower, ""
    if extension not in _SECRET_DATA_EXTENSIONS:
        return False
    if stem.startswith(_SECRET_NAME_PREFIXES):
        return True
    for marker in _SECRET_NAME_MARKERS:
        if (
            stem == marker
            or stem.startswith((f"{marker}-", f"{marker}_", f"{marker}."))
            or stem.endswith((f"-{marker}", f"_{marker}", f".{marker}"))
        ):
            return True
        if any(
            f"{separator}{marker}{separator}" in stem for separator in ("-", "_", ".")
        ):
            return True
    return False


def _excluded_name(name: str, *, is_directory: bool = False) -> bool:
    lower = name.lower()
    if (
        lower in _EXCLUDED_NAMES
        or lower.startswith(".env.")
        or lower.endswith(".env")
        or Path(lower).suffix in _EXCLUDED_SUFFIXES
    ):
        return True
    return not is_directory and _credential_like_file_name(lower)


def _excluded(path: Path, *, is_directory: bool = False) -> bool:
    return _excluded_name(path.name, is_directory=is_directory)


def _is_reparse(info: os.stat_result) -> bool:
    flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & flag
    )


def _identity(info: os.stat_result) -> tuple[int, int]:
    return (int(info.st_dev), int(info.st_ino))


def _pump(
    reader: BinaryIO,
    writer: BinaryIO,
    total_bytes: int,
    max_bytes: int,
) -> int:
    while chunk := reader.read(65536):
        total_bytes += len(chunk)
        if total_bytes > max_bytes:
            raise SnapshotError("Snapshot size limit exceeded")
        writer.write(chunk)
    return total_bytes


def _fchmod(descriptor: int, mode: int) -> None:
    fchmod = getattr(os, "fchmod", None)
    if fchmod is None:
        raise SnapshotError("POSIX permissions are unavailable on this platform")
    fchmod(descriptor, mode)


def _copy_tree_posix(
    source: Path,
    destination: Path,
    max_bytes: int,
    max_entries: int,
) -> None:
    dir_flags = (
        os.O_RDONLY
        | getattr(os, "O_DIRECTORY", 0)
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_CLOEXEC", 0)
    )
    file_flags = (
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NONBLOCK", 0)
    )
    try:
        source_before = os.lstat(source)
    except OSError as exc:
        raise SnapshotError("Invalid snapshot source") from exc
    if not stat.S_ISDIR(source_before.st_mode) or _is_reparse(source_before):
        raise SnapshotError("Invalid snapshot source")
    try:
        source_fd = os.open(source, dir_flags)
    except OSError as exc:
        raise SnapshotError("Invalid snapshot source") from exc
    try:
        opened = os.fstat(source_fd)
        if (
            not stat.S_ISDIR(opened.st_mode)
            or _is_reparse(opened)
            or _identity(opened) != _identity(source_before)
        ):
            raise SnapshotError("Snapshot source changed during validation")
        try:
            destination_fd = os.open(destination, dir_flags)
        except OSError as exc:
            raise SnapshotError("Unable to prepare workspace snapshot") from exc
    except BaseException:
        os.close(source_fd)
        raise

    total_bytes = 0
    total_entries = 0
    stack: list[tuple[int, int]] = [(source_fd, destination_fd)]
    try:
        while stack:
            current_source, current_destination = stack.pop()
            try:
                try:
                    names = sorted(os.listdir(current_source))
                except OSError as exc:
                    raise SnapshotError(
                        "Unable to read workspace directory for snapshot"
                    ) from exc
                for name in names:
                    total_entries += 1
                    if total_entries > max_entries:
                        raise SnapshotError("Snapshot entry limit exceeded")
                    try:
                        info = os.stat(
                            name,
                            dir_fd=current_source,
                            follow_symlinks=False,
                        )
                    except OSError as exc:
                        raise SnapshotError(
                            "Workspace entry changed during snapshot"
                        ) from exc
                    if _is_reparse(info):
                        continue
                    is_directory = stat.S_ISDIR(info.st_mode)
                    if _excluded_name(name, is_directory=is_directory):
                        continue
                    if is_directory:
                        try:
                            child_source = os.open(
                                name, dir_flags, dir_fd=current_source
                            )
                        except OSError as exc:
                            raise SnapshotError(
                                "Workspace directory changed during snapshot"
                            ) from exc
                        try:
                            child_info = os.fstat(child_source)
                            if (
                                not stat.S_ISDIR(child_info.st_mode)
                                or _is_reparse(child_info)
                                or _identity(child_info) != _identity(info)
                            ):
                                raise SnapshotError(
                                    "Workspace directory changed during snapshot"
                                )
                            try:
                                os.mkdir(name, 0o700, dir_fd=current_destination)
                                child_destination = os.open(
                                    name, dir_flags, dir_fd=current_destination
                                )
                            except OSError as exc:
                                raise SnapshotError(
                                    "Unable to prepare snapshot directory"
                                ) from exc
                        except BaseException:
                            os.close(child_source)
                            raise
                        try:
                            _fchmod(child_destination, 0o700)
                        except BaseException:
                            os.close(child_source)
                            os.close(child_destination)
                            raise
                        stack.append((child_source, child_destination))
                        continue
                    if not stat.S_ISREG(info.st_mode):
                        continue
                    try:
                        file_source = os.open(name, file_flags, dir_fd=current_source)
                    except OSError as exc:
                        raise SnapshotError(
                            "Workspace file changed during snapshot"
                        ) from exc
                    file_destination = -1
                    try:
                        file_info = os.fstat(file_source)
                        if (
                            not stat.S_ISREG(file_info.st_mode)
                            or _is_reparse(file_info)
                            or _identity(file_info) != _identity(info)
                        ):
                            raise SnapshotError(
                                "Workspace file changed during snapshot"
                            )
                        try:
                            file_destination = os.open(
                                name,
                                os.O_WRONLY
                                | os.O_CREAT
                                | os.O_EXCL
                                | getattr(os, "O_NOFOLLOW", 0)
                                | getattr(os, "O_CLOEXEC", 0),
                                0o600,
                                dir_fd=current_destination,
                            )
                        except OSError as exc:
                            raise SnapshotError(
                                "Unable to prepare snapshot file"
                            ) from exc
                        _fchmod(
                            file_destination,
                            0o600 | (stat.S_IMODE(file_info.st_mode) & 0o111),
                        )
                        reader = os.fdopen(file_source, "rb")
                        file_source = -1
                        try:
                            writer = os.fdopen(file_destination, "wb")
                            file_destination = -1
                            try:
                                total_bytes = _pump(
                                    reader,
                                    writer,
                                    total_bytes,
                                    max_bytes,
                                )
                            finally:
                                writer.close()
                        finally:
                            reader.close()
                    finally:
                        if file_source >= 0:
                            os.close(file_source)
                        if file_destination >= 0:
                            os.close(file_destination)
            finally:
                os.close(current_source)
                os.close(current_destination)
    finally:
        for source_descriptor, destination_descriptor in stack:
            os.close(source_descriptor)
            os.close(destination_descriptor)


def _copy_windows_file(
    entry: Path,
    target: Path,
    expected_identity: tuple[int, int, int],
    total_bytes: int,
    max_bytes: int,
) -> int:
    import msvcrt

    from catch._winfs import close_handle, open_pinned_file

    try:
        handle, opened = open_pinned_file(entry)
    except OSError as exc:
        raise SnapshotError("Workspace file changed during snapshot") from exc
    if opened != expected_identity:
        close_handle(handle)
        raise SnapshotError("Workspace file changed during snapshot")
    try:
        descriptor = vars(msvcrt)["open_osfhandle"](
            handle, os.O_RDONLY | getattr(os, "O_BINARY", 0)
        )
    except BaseException:
        close_handle(handle)
        raise
    descriptor_owned = True
    try:
        reader = os.fdopen(descriptor, "rb")
        descriptor_owned = False
        try:
            with target.open("xb") as writer:
                total_bytes = _pump(reader, writer, total_bytes, max_bytes)
        finally:
            reader.close()
    finally:
        if descriptor_owned:
            os.close(descriptor)
    return total_bytes


def _copy_tree_windows(
    source: Path,
    destination: Path,
    max_bytes: int,
    max_entries: int,
) -> None:
    from catch._winfs import (
        close_handle,
        identity_from_stat,
        open_pinned_directory,
    )

    handles: list[int] = []
    try:
        try:
            source_info = os.lstat(source)
            root_handle, opened = open_pinned_directory(source)
        except OSError as exc:
            raise SnapshotError("Invalid snapshot source") from exc
        handles.append(root_handle)
        if (
            not stat.S_ISDIR(source_info.st_mode)
            or _is_reparse(source_info)
            or opened != identity_from_stat(source_info)
        ):
            raise SnapshotError("Snapshot source changed during validation")

        total_bytes = 0
        total_entries = 0
        stack = [(source, destination)]
        while stack:
            current_source, current_destination = stack.pop()
            try:
                names = sorted(os.listdir(current_source))
            except OSError as exc:
                raise SnapshotError(
                    "Unable to read workspace directory for snapshot"
                ) from exc
            for name in names:
                total_entries += 1
                if total_entries > max_entries:
                    raise SnapshotError("Snapshot entry limit exceeded")
                entry = current_source / name
                try:
                    info = os.lstat(entry)
                except OSError as exc:
                    raise SnapshotError(
                        "Workspace entry changed during snapshot"
                    ) from exc
                if _is_reparse(info):
                    continue
                is_directory = stat.S_ISDIR(info.st_mode)
                if _excluded_name(name, is_directory=is_directory):
                    continue
                target = current_destination / name
                if is_directory:
                    try:
                        child_handle, child_identity = open_pinned_directory(entry)
                    except OSError as exc:
                        raise SnapshotError(
                            "Workspace directory changed during snapshot"
                        ) from exc
                    handles.append(child_handle)
                    if child_identity != identity_from_stat(info):
                        raise SnapshotError(
                            "Workspace directory changed during snapshot"
                        )
                    try:
                        target.mkdir()
                    except OSError as exc:
                        raise SnapshotError(
                            "Unable to prepare snapshot directory"
                        ) from exc
                    stack.append((entry, target))
                elif stat.S_ISREG(info.st_mode):
                    total_bytes = _copy_windows_file(
                        entry,
                        target,
                        identity_from_stat(info),
                        total_bytes,
                        max_bytes,
                    )
    finally:
        for handle in reversed(handles):
            close_handle(handle)


def _copy_tree(
    source: Path,
    destination: Path,
    max_bytes: int,
    max_entries: int,
) -> None:
    if os.name == "posix":
        _copy_tree_posix(source, destination, max_bytes, max_entries)
    elif os.name == "nt":
        _copy_tree_windows(source, destination, max_bytes, max_entries)
    else:
        raise SnapshotError("Workspace snapshots are unsupported on this platform")


@contextmanager
def workspace_snapshot(
    root: Path,
    *,
    max_bytes: int = 536870912,
    max_entries: int = 50000,
) -> Iterator[Path]:
    """Create a private, bounded, disposable repository snapshot."""

    if max_bytes <= 0 or max_entries <= 0:
        raise ValueError("Invalid snapshot limits")

    try:
        root_info = os.lstat(root)
    except OSError as exc:
        raise SnapshotError("Invalid snapshot source") from exc
    if not stat.S_ISDIR(root_info.st_mode) or _is_reparse(root_info):
        raise SnapshotError("Invalid snapshot source")

    with TemporaryDirectory(prefix="catch-snapshot-") as temporary:
        destination = Path(temporary) / "workspace"

        try:
            destination.mkdir()

            if os.name == "posix":
                os.chmod(temporary, 0o700)
                os.chmod(destination, 0o700)

            _copy_tree(
                root,
                destination,
                max_bytes,
                max_entries,
            )
        except OSError as exc:
            raise SnapshotError("Unable to create workspace snapshot") from exc

        yield destination


# Capabilities are identity-checked against a private live registry. Possession
# alone is insufficient after the owning snapshot context exits.
class SnapshotCapability:
    __slots__ = ()


_active_snapshots: dict[SnapshotCapability, Path] = {}


@contextmanager
def authorized_workspace_snapshot(
    root: Path, *, max_bytes: int = 536870912, max_entries: int = 50000
) -> Iterator[tuple[Path, SnapshotCapability]]:
    """Create an engine-owned snapshot with a lifetime-bound execution grant."""
    with workspace_snapshot(root, max_bytes=max_bytes, max_entries=max_entries) as path:
        capability = SnapshotCapability()
        _active_snapshots[capability] = path.resolve(strict=True)
        try:
            yield path, capability
        finally:
            _active_snapshots.pop(capability, None)


def is_authorized_snapshot(capability: SnapshotCapability, root: Path) -> bool:
    """Require the exact live capability and its original workspace root."""
    try:
        expected = _active_snapshots.get(capability)
        return (
            expected is not None
            and not root.is_symlink()
            and not root.is_junction()
            and root.is_dir()
            and root.samefile(expected)
        )
    except (OSError, RuntimeError, ValueError, TypeError):
        return False
