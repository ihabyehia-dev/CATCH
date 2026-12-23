from pathlib import Path

from catch.selection.contract import audit_pure_test_contract


def test_pure_subset_is_recognized(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "src" / "alpha.py").write_text("def value():\n    return 1\n")
    (tmp_path / "tests" / "test_alpha.py").write_text(
        "from alpha import value\n\ndef test_value():\n    assert value() == 1\n"
    )
    audit = audit_pure_test_contract(tmp_path)
    assert audit.eligible
    assert audit.test_sources == (("tests/test_alpha.py::test_value", "src/alpha.py"),)


def test_dynamic_import_fails_closed(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "src" / "alpha.py").write_text(
        "def value():\n    return __import__('os').getpid()\n"
    )
    (tmp_path / "tests" / "test_alpha.py").write_text(
        "from alpha import value\n\ndef test_value():\n    assert value() == 1\n"
    )
    assert not audit_pure_test_contract(tmp_path).eligible


def test_pytest_hooks_fail_closed(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "src" / "alpha.py").write_text("def value():\n    return 1\n")
    (tmp_path / "tests" / "test_alpha.py").write_text(
        "from alpha import value\n\ndef test_value():\n    assert value() == 1\n"
    )
    (tmp_path / "tests" / "conftest.py").write_text("\n")
    assert not audit_pure_test_contract(tmp_path).eligible
