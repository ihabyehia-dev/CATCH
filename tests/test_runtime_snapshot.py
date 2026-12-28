import os
import stat
from pathlib import Path

import pytest

from catch.runtime.backends._snapshot import SnapshotError, workspace_snapshot
from catch.runtime.models import ExecutionBudget


def test_snapshot_copies_files(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text("print('hello')")

    with workspace_snapshot(tmp_path) as snapshot:
        assert snapshot != tmp_path
        assert (snapshot / "main.py").read_text() == "print('hello')"


def test_snapshot_copies_nested_files(tmp_path: Path) -> None:
    package = tmp_path / "package"
    package.mkdir()
    (package / "module.py").write_text("value = 42")

    with workspace_snapshot(tmp_path) as snapshot:
        assert (snapshot / "package" / "module.py").read_text() == "value = 42"


def test_snapshot_protects_original(tmp_path: Path) -> None:
    original = tmp_path / "main.py"
    original.write_text("original")

    with workspace_snapshot(tmp_path) as snapshot:
        (snapshot / "main.py").write_text("modified")

    assert original.read_text() == "original"


def test_snapshot_excludes_sensitive_files(tmp_path: Path) -> None:
    for name in (
        ".env",
        ".env.local",
        "private.pem",
        "secret.key",
    ):
        (tmp_path / name).write_text("secret")

    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("secret")
    (tmp_path / "main.py").write_text("safe")

    with workspace_snapshot(tmp_path) as snapshot:
        assert sorted(entry.name for entry in snapshot.iterdir()) == ["main.py"]


def test_snapshot_excludes_expanded_credential_and_secret_files(
    tmp_path: Path,
) -> None:
    excluded_files = (
        ".env.production",
        "production.env",
        ".pypirc",
        ".netrc",
        "_netrc",
        ".npmrc",
        ".yarnrc.yml",
        ".git-credentials",
        ".pgpass",
        ".my.cnf",
        ".vault-token",
        ".dockercfg",
        ".htpasswd",
        ".s3cfg",
        ".envrc",
        "id_rsa",
        "id_ed25519",
        "credentials.json",
        "gcp-credentials.json",
        "service-account.json",
        "application_default_credentials.json",
        "secrets.yaml",
        "customer_secret_config.json",
        "client_secret.json",
        "private.p8",
        "server.key",
        "cert.p12",
        "cert.pfx",
        "auth.ppk",
        "keystore.jks",
        "vault.kdbx",
        "terraform.tfstate",
        "production.tfvars",
        "CREDENTIALS.JSON",
        "Server.PEM",
    )
    for name in excluded_files:
        (tmp_path / name).write_text("secret-value", encoding="utf-8")

    excluded_directories = (
        ".ssh",
        ".aws",
        ".docker",
        ".gnupg",
        ".kube",
        ".azure",
        ".gcloud",
        ".terraform.d",
    )
    for directory in excluded_directories:
        (tmp_path / directory).mkdir()
        (tmp_path / directory / "credentials").write_text(
            "secret-value", encoding="utf-8"
        )

    preserved_files = (
        "app.py",
        "secrets.py",
        "credentials.py",
        "test_secret_helper.py",
        "config.json",
        "settings.yaml",
        "pyproject.toml",
        "package.json",
        "README.md",
        "notes.txt",
        "public.pub",
    )
    for name in preserved_files:
        (tmp_path / name).write_text("safe", encoding="utf-8")
    package = tmp_path / "secrets"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "vault.py").write_text("safe", encoding="utf-8")

    with workspace_snapshot(tmp_path) as snapshot:
        copied = {
            str(path.relative_to(snapshot)).replace("\\", "/")
            for path in snapshot.rglob("*")
            if path.is_file()
        }
        assert copied == {
            *preserved_files,
            "secrets/__init__.py",
            "secrets/vault.py",
        }


def test_snapshot_excluded_secret_does_not_consume_byte_budget(
    tmp_path: Path,
) -> None:
    (tmp_path / "credentials.json").write_text("x" * 100, encoding="utf-8")
    (tmp_path / "main.py").write_text("ok", encoding="utf-8")

    with workspace_snapshot(tmp_path, max_bytes=10) as snapshot:
        assert not (snapshot / "credentials.json").exists()
        assert (snapshot / "main.py").read_text(encoding="utf-8") == "ok"


def test_snapshot_cleanup(tmp_path: Path) -> None:
    with workspace_snapshot(tmp_path) as snapshot:
        assert snapshot.exists()

    assert not snapshot.exists()


def test_snapshot_cleanup_after_exception(tmp_path: Path) -> None:
    paths: list[Path] = []

    def fail_inside_snapshot() -> None:
        with workspace_snapshot(tmp_path) as snapshot:
            paths.append(snapshot)
            raise RuntimeError("execution failed")

    with pytest.raises(RuntimeError, match="execution failed"):
        fail_inside_snapshot()

    assert len(paths) == 1
    assert not paths[0].exists()


def test_snapshot_size_limit(tmp_path: Path) -> None:
    (tmp_path / "large.txt").write_bytes(b"x" * 100)

    with (
        pytest.raises(SnapshotError, match="size limit"),
        workspace_snapshot(tmp_path, max_bytes=10),
    ):
        pytest.fail("Oversized snapshot was accepted")


def test_snapshot_entry_limit(tmp_path: Path) -> None:
    for index in range(3):
        (tmp_path / f"{index}.txt").touch()

    with (
        pytest.raises(SnapshotError, match="entry limit"),
        workspace_snapshot(tmp_path, max_entries=2),
    ):
        pytest.fail("Oversized snapshot was accepted")


def test_snapshot_skips_symlinks(tmp_path: Path) -> None:
    original = tmp_path / "original.txt"
    original.write_text("content")
    link = tmp_path / "link.txt"

    try:
        link.symlink_to(original)
    except OSError:
        pytest.skip("Symbolic links unavailable")

    with workspace_snapshot(tmp_path) as snapshot:
        assert not (snapshot / "link.txt").exists()
        assert (snapshot / "original.txt").exists()


def test_snapshot_invalid_source(tmp_path: Path) -> None:
    with (
        pytest.raises(SnapshotError, match="Invalid snapshot"),
        workspace_snapshot(tmp_path / "missing"),
    ):
        pytest.fail("Invalid source was accepted")


def test_invalid_snapshot_byte_budget() -> None:
    with pytest.raises(ValueError):
        ExecutionBudget(max_snapshot_bytes=0)


def test_invalid_snapshot_entry_budget() -> None:
    with pytest.raises(ValueError):
        ExecutionBudget(max_snapshot_entries=0)


@pytest.mark.skipif(
    os.name != "posix",
    reason="POSIX permissions required",
)
def test_snapshot_private_permissions(tmp_path: Path) -> None:
    package = tmp_path / "package"
    package.mkdir()

    source = package / "module.py"
    source.write_text("value = 42")
    source.chmod(0o600)

    with workspace_snapshot(tmp_path) as snapshot:
        paths = (
            snapshot.parent,
            snapshot,
            snapshot / "package",
        )

        for path in paths:
            assert stat.S_IMODE(path.stat().st_mode) == 0o700

        copied = snapshot / "package" / "module.py"
        assert stat.S_IMODE(copied.stat().st_mode) == 0o600
        assert copied.read_text() == "value = 42"

    assert source.read_text() == "value = 42"


@pytest.mark.skipif(
    os.name != "posix",
    reason="POSIX permissions required",
)
def test_snapshot_preserves_executable_bits(tmp_path: Path) -> None:
    source = tmp_path / "script.sh"
    source.write_text("#!/bin/sh\nexit 0\n")
    source.chmod(0o700)

    with workspace_snapshot(tmp_path) as snapshot:
        copied = snapshot / "script.sh"

        assert stat.S_IMODE(copied.stat().st_mode) == 0o700
        assert copied.read_text() == "#!/bin/sh\nexit 0\n"

    assert stat.S_IMODE(source.stat().st_mode) == 0o700


def test_snapshot_entry_limit_counts_excluded_entries(tmp_path: Path) -> None:
    (tmp_path / "credentials.json").write_text("secret", encoding="utf-8")
    (tmp_path / "main.py").write_text("safe", encoding="utf-8")
    with (
        pytest.raises(SnapshotError, match="entry limit"),
        workspace_snapshot(tmp_path, max_entries=1),
    ):
        pytest.fail("Excluded entries must still count toward the entry limit")


@pytest.mark.skipif(os.name != "nt", reason="Windows pinned-handle race test")
def test_snapshot_windows_detects_file_substitution(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from catch import _winfs

    (tmp_path / "main.py").write_text("safe", encoding="utf-8")
    real_open = _winfs.open_pinned_file

    def raced_open(path: Path) -> tuple[int, tuple[int, int, int]]:
        handle, identity = real_open(path)
        return handle, (identity[0], identity[1] + 1, identity[2])

    monkeypatch.setattr(_winfs, "open_pinned_file", raced_open)
    with (
        pytest.raises(SnapshotError, match="changed during snapshot"),
        workspace_snapshot(tmp_path),
    ):
        pytest.fail("Substituted file was copied")


@pytest.mark.skipif(os.name != "nt", reason="Windows pinned-handle race test")
def test_snapshot_windows_detects_directory_substitution(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from catch import _winfs

    package = tmp_path / "package"
    package.mkdir()
    (package / "module.py").write_text("value = 1", encoding="utf-8")
    real_open = _winfs.open_pinned_directory

    def raced_open(path: Path) -> tuple[int, tuple[int, int, int]]:
        handle, identity = real_open(path)
        if path.name == "package":
            return handle, (identity[0], identity[1] + 1, identity[2])
        return handle, identity

    monkeypatch.setattr(_winfs, "open_pinned_directory", raced_open)
    with (
        pytest.raises(SnapshotError, match="changed during snapshot"),
        workspace_snapshot(tmp_path),
    ):
        pytest.fail("Substituted directory was traversed")


def test_snapshot_rejects_symlink_root(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    (real / "main.py").write_text("x = 1", encoding="utf-8")
    link = tmp_path / "link"
    try:
        link.symlink_to(real, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory symlinks unavailable")
    with (
        pytest.raises(SnapshotError, match="Invalid snapshot source"),
        workspace_snapshot(link),
    ):
        pytest.fail("Symlink root was accepted")
