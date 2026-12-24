"""Release gate: unsupported pytest features must never authorize exclusions."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from catch.selection.pytest_pure import run_pure_pytest


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, timeout=20
    )


@pytest.mark.parametrize(
    ("filename", "content"),
    [
        (
            "tests/conftest.py",
            "import pytest\n@pytest.fixture\ndef shared():\n    return 1\n",
        ),
        (
            "tests/test_dynamic.py",
            "import importlib\ndef test_dynamic():\n    assert importlib.import_module('module0').value() == 0\n",
        ),
        (
            "tests/test_parameter.py",
            "import pytest\n@pytest.mark.parametrize('x', [1])\ndef test_x(x):\n    assert x == 1\n",
        ),
        (
            "tests/test_hook.py",
            "def pytest_collection_modifyitems(items):\n    items.clear()\n",
        ),
        ("pytest.ini", "[pytest]\naddopts = -q\n"),
        ("tests/test_syntax.py", "def test_bad(:\n    pass\n"),
        (
            "src/module1.py",
            "from module0 import value\ndef other():\n    return value()\n",
        ),
    ],
)
def test_unsupported_feature_fails_closed(
    tmp_path: Path, filename: str, content: str
) -> None:
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "src/module0.py").write_text(
        "def value():\n    return 0\n", encoding="utf-8"
    )
    (root / "tests/test_module0.py").write_text(
        "from module0 import value\n\ndef test_value():\n    assert value() == 0\n",
        encoding="utf-8",
    )
    _git(root, "init", "-q")
    _git(root, "add", ".")
    _git(
        root,
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.org",
        "commit",
        "-qm",
        "base",
    )
    (root / "src/module0.py").write_text(
        "def value():\n    return 0\n\n", encoding="utf-8"
    )
    path = root / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    result = run_pure_pytest(root)
    assert result.status == "fallback", (filename, result)
    assert result.returncode is None
    assert not result.excluded
