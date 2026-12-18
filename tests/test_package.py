"""Packaging checks."""

from importlib import metadata

from catch import __version__


def test_distribution_name_and_version():
    distribution = metadata.distribution("catch-testing")
    assert distribution.metadata["Name"] == "catch-testing"
    assert distribution.version == __version__


def test_no_runtime_dependencies():
    requires = metadata.requires("catch-testing") or []
    assert [
        requirement for requirement in requires if "extra ==" not in requirement
    ] == []


def test_dev_extra_declares_tooling():
    dev = " ".join(metadata.requires("catch-testing") or [])
    assert "pytest" in dev
    assert "ruff" in dev
    assert "mypy" in dev


def test_python_requirement():
    assert (
        metadata.distribution("catch-testing").metadata["Requires-Python"] == ">=3.12"
    )


def test_license_metadata():
    assert (
        metadata.distribution("catch-testing").metadata["License-Expression"] == "MIT"
    )
