"""Phase 2C configuration regression tests."""

from __future__ import annotations

import pytest

from catch.config import CatchConfig, ConfigurationError, load_config
from catch.lens import analyze_repository


def test_defaults_preserve_legacy_options(tmp_path):
    config = load_config(tmp_path)
    assert config.max_file_bytes == 2 * 1024 * 1024
    assert config.max_entries == 100_000
    assert config.complexity_threshold == 10


def test_precedence_and_ignore_patterns(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[tool.catch]\nmax_file_bytes = 100\nignored_files = ["*_generated.py"]\n',
        encoding="utf-8",
    )
    (tmp_path / "catch.toml").write_text("max_file_bytes = 200\n", encoding="utf-8")
    (tmp_path / "keep.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "foo_generated.py").write_text("x = 2\n", encoding="utf-8")
    config = load_config(tmp_path, overrides={"max_file_bytes": 300})
    assert config.max_file_bytes == 300
    report = analyze_repository(tmp_path, options=config.discovery_options())
    assert [item.path for item in report.files] == ["keep.py"]


@pytest.mark.parametrize(
    "contents",
    [
        "max_file_bytes = -1\n",
        "max_entries = true\n",
        "complexity_threshold = 0\n",
        "unknown_setting = 1\n",
        'ignored_files = "not an array"\n',
        'ignored_directories = ["../escape"]\n',
    ],
)
def test_invalid_settings_rejected(tmp_path, contents):
    (tmp_path / "catch.toml").write_text(contents, encoding="utf-8")
    with pytest.raises(ConfigurationError):
        load_config(tmp_path)


def test_missing_explicit_config_rejected(tmp_path):
    with pytest.raises(ConfigurationError, match="does not exist"):
        load_config(tmp_path, config_file=tmp_path / "missing.toml")


def test_invalid_toml_rejected(tmp_path):
    (tmp_path / "catch.toml").write_text("broken = [\n", encoding="utf-8")
    with pytest.raises(ConfigurationError):
        load_config(tmp_path)


def test_symlink_config_rejected(tmp_path):
    target = tmp_path / "real.toml"
    target.write_text("max_entries = 10\n", encoding="utf-8")
    try:
        (tmp_path / "catch.toml").symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    with pytest.raises(ConfigurationError):
        load_config(tmp_path)


def test_typed_model_rejects_boolean_budget():
    with pytest.raises(ConfigurationError):
        CatchConfig(max_total_bytes=True)
