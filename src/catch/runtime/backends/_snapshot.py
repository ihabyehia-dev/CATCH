import os
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

_EXCLUDED_NAMES = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".env",
        ".ssh",
        ".aws",
        ".docker",
        "node_modules",
    }
)

_EXCLUDED_SUFFIXES = frozenset(
    {
        ".pem",
        ".key",
        ".p12",
        ".pfx",
        ".pyc",
    }
)


class SnapshotError(RuntimeError):
    """Raised when a workspace snapshot cannot be created."""


def _excluded(path: Path) -> bool:
    name = path.name.lower()

    return (
        name in _EXCLUDED_NAMES
        or name.startswith(".env.")
        or path.suffix.lower() in _EXCLUDED_SUFFIXES
    )


def _copy_tree(
    source: Path,
    destination: Path,
    max_bytes: int,
    max_entries: int,
) -> None:
    total_bytes = 0
    total_entries = 0
    pending = [(source, destination)]

    while pending:
        current_source, current_destination = pending.pop()

        for entry in current_source.iterdir():
            total_entries += 1

            if total_entries > max_entries:
                raise SnapshotError("Snapshot entry limit exceeded")

            if _excluded(entry):
                continue

            if entry.is_symlink() or entry.is_junction():
                continue

            target = current_destination / entry.name

            if entry.is_dir():
                target.mkdir()

                if os.name == "posix":
                    os.chmod(target, 0o700)

                pending.append((entry, target))
                continue

            if not entry.is_file():
                continue

            with entry.open("rb") as reader, target.open("xb") as writer:
                while chunk := reader.read(65536):
                    total_bytes += len(chunk)

                    if total_bytes > max_bytes:
                        raise SnapshotError("Snapshot size limit exceeded")

                    writer.write(chunk)

            if os.name == "posix":
                executable_bits = stat.S_IMODE(entry.stat().st_mode) & 0o111
                os.chmod(target, 0o600 | executable_bits)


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

    if not root.is_dir():
        raise SnapshotError("Invalid snapshot source")

    with TemporaryDirectory(prefix="catch-snapshot-") as temporary:
        destination = Path(temporary) / "workspace"

        try:
            destination.mkdir()

            if os.name == "posix":
                os.chmod(temporary, 0o700)
                os.chmod(destination, 0o700)

            _copy_tree(
                root.resolve(),
                destination,
                max_bytes,
                max_entries,
            )
        except OSError as exc:
            raise SnapshotError("Unable to create workspace snapshot") from exc

        yield destination
