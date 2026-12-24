"""Real Phase 3 local backend differential checks for audited pytest selection."""

from __future__ import annotations

from pathlib import Path

from catch.runtime.backends.local import LocalBackend
from catch.selection.pytest_pure import run_pure_pytest
from test_selection_pytest_differential import _project


def test_phase3_backend_matches_full_pytest(tmp_path: Path) -> None:
    root = _project(tmp_path / "repo", modules=4, changed=1, failing=False)
    backend = LocalBackend()
    optimized = run_pure_pytest(root, backend=backend)
    full = run_pure_pytest(root, backend=backend, optimized=False)
    assert optimized.status == "optimized", optimized.reasons
    assert optimized.returncode == full.returncode == 0
    assert len(optimized.selected) == 1
    assert len(full.selected) == 4


def test_phase3_backend_preserves_pytest_failure(tmp_path: Path) -> None:
    root = _project(tmp_path / "repo", modules=3, changed=1, failing=True)
    optimized = run_pure_pytest(root, backend=LocalBackend())
    full = run_pure_pytest(root, backend=LocalBackend(), optimized=False)
    assert optimized.returncode == full.returncode == 1


def test_phase3_backend_audit_rejection_does_not_execute(tmp_path: Path) -> None:
    root = _project(tmp_path / "repo", modules=2, changed=1, failing=False)
    (root / "pytest.ini").write_text("[pytest]\n")
    result = run_pure_pytest(root, backend=LocalBackend())
    assert result.status == "fallback"
    assert result.returncode is None
