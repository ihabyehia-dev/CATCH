"""Verify a built distribution in a fresh, isolated environment."""

from __future__ import annotations

import argparse
import os
import subprocess
import tempfile
import venv
from pathlib import Path


def verify(wheel: Path) -> None:
    wheel = wheel.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="catch-wheel-") as directory:
        root = Path(directory)
        environment = root / "venv"
        venv.EnvBuilder(with_pip=True).create(environment)
        interpreter = environment / (
            "Scripts/python.exe" if os.name == "nt" else "bin/python"
        )
        subprocess.run(
            [
                str(interpreter),
                "-m",
                "pip",
                "install",
                "--no-index",
                "--no-deps",
                str(wheel),
            ],
            cwd=root,
            check=True,
            timeout=60,
        )
        subprocess.run(
            [
                str(interpreter),
                "-I",
                "-c",
                "from catch.lens import SCHEMA_VERSION; "
                "from catch import __version__; "
                "from importlib.metadata import version; "
                "assert version('catch-testing') == __version__; "
                "assert SCHEMA_VERSION == 1",
            ],
            cwd=root,
            check=True,
            timeout=30,
        )
        scripts = subprocess.check_output(
            [
                str(interpreter),
                "-I",
                "-c",
                "import sysconfig; print(sysconfig.get_path('scripts'))",
            ],
            cwd=root,
            text=True,
            timeout=30,
        ).strip()
        command = Path(scripts) / ("catch.exe" if os.name == "nt" else "catch")
        version = subprocess.check_output(
            [str(interpreter), "-I", "-m", "catch", "--version"],
            cwd=root,
            text=True,
            timeout=30,
        )
        assert (
            subprocess.check_output(
                [str(command), "--version"], cwd=root, text=True, timeout=30
            )
            == version
        )
        print("Installed wheel and CLI verified:", version.strip())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dist", type=Path)
    args = parser.parse_args()
    wheels = sorted(args.dist.glob("catch_testing-*.whl"))
    if len(wheels) != 1:
        parser.error("expected exactly one CATCH wheel")
    verify(wheels[0])


if __name__ == "__main__":
    main()
