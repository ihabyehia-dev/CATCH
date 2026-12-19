"""Validated, dependency-free project configuration for CATCH Lens."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from catch.lens.discovery import (
    DEFAULT_IGNORED_DIRECTORIES,
    DEFAULT_IGNORED_DIRECTORY_GLOBS,
    DEFAULT_MAX_ENTRIES,
    DEFAULT_MAX_FILE_BYTES,
    DiscoveryOptions,
    validate_root,
)


class ConfigurationError(ValueError):
    """Invalid or unreadable CATCH project configuration."""


@dataclass(frozen=True)
class CatchConfig:
    """Effective configuration. Optional budgets apply to ``--format budget``."""

    ignored_directories: tuple[str, ...] = tuple(sorted(DEFAULT_IGNORED_DIRECTORIES))
    ignored_directory_globs: tuple[str, ...] = DEFAULT_IGNORED_DIRECTORY_GLOBS
    ignored_files: tuple[str, ...] = ()
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES
    max_entries: int = DEFAULT_MAX_ENTRIES
    complexity_threshold: int = 10
    max_discovered_files: int | None = None
    max_analyzed_files: int | None = None
    max_total_bytes: int | None = None
    max_ast_nodes: int | None = None
    max_duration_seconds: int | None = None

    def __post_init__(self) -> None:
        for key in (
            "max_file_bytes",
            "max_entries",
            "complexity_threshold",
            "max_discovered_files",
            "max_analyzed_files",
            "max_total_bytes",
            "max_ast_nodes",
            "max_duration_seconds",
        ):
            value = getattr(self, key)
            if value is not None and (
                type(value) is not int or value < (0 if key == "max_file_bytes" else 1)
            ):
                raise ConfigurationError(
                    f"{key} must be a valid non-negative/positive integer"
                )
        if self.max_entries > 10_000_000:
            raise ConfigurationError("max_entries must be at most 10000000")
        for key in ("ignored_directories", "ignored_directory_globs", "ignored_files"):
            patterns = getattr(self, key)
            if not isinstance(patterns, tuple) or any(
                not isinstance(pattern, str) or not pattern or chr(0) in pattern
                for pattern in patterns
            ):
                raise ConfigurationError(f"{key} must contain nonempty strings")
        if any(
            "/" in name or "\\" in name or name in (".", "..")
            for name in self.ignored_directories
        ):
            raise ConfigurationError(
                "ignored_directories must contain directory names, not paths"
            )

    def discovery_options(self) -> DiscoveryOptions:
        return DiscoveryOptions(
            ignored_directory_names=frozenset(self.ignored_directories),
            ignored_directory_globs=self.ignored_directory_globs,
            ignored_file_globs=self.ignored_files,
            max_file_bytes=self.max_file_bytes,
            max_entries=self.max_entries,
        )


_FIELDS = frozenset(CatchConfig.__dataclass_fields__)


def _validate_table(data: object, source: str) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ConfigurationError(f"{source}: expected a TOML table")
    unknown = set(data) - _FIELDS
    if unknown:
        raise ConfigurationError(
            f"{source}: unknown settings: {', '.join(sorted(unknown))}"
        )
    result: dict[str, Any] = {}
    for key, value in data.items():
        if key in ("ignored_directories", "ignored_directory_globs", "ignored_files"):
            if not isinstance(value, list) or any(
                not isinstance(x, str) for x in value
            ):
                raise ConfigurationError(f"{source}: {key} must be an array of strings")
            result[key] = tuple(value)
        else:
            result[key] = value
    return result


def _read_toml(path: Path) -> dict[str, Any]:
    try:
        if path.is_symlink() or not path.is_file():
            raise ConfigurationError(
                f"{path.name}: configuration must be a regular file"
            )
        if path.stat().st_size > 1_048_576:
            raise ConfigurationError(f"{path.name}: configuration exceeds 1 MiB")
        with path.open("rb") as stream:
            raw = stream.read(1_048_577)
        if len(raw) > 1_048_576:
            raise ConfigurationError(f"{path.name}: configuration exceeds 1 MiB")
        parsed = tomllib.loads(raw.decode("utf-8"))
    except (OSError, UnicodeError, tomllib.TOMLDecodeError) as exc:
        raise ConfigurationError(
            f"{path.name}: unable to read valid UTF-8 TOML"
        ) from exc
    return parsed


def load_config(
    root: Path | str,
    *,
    config_file: Path | str | None = None,
    overrides: dict[str, Any] | None = None,
) -> CatchConfig:
    """Load pyproject [tool.catch], then optional catch.toml, then CLI overrides.

    Explicit config_file replaces auto-discovered catch.toml, not pyproject.toml.
    """
    directory = validate_root(root)
    settings: dict[str, Any] = {}
    pyproject = directory / "pyproject.toml"
    if pyproject.exists() or pyproject.is_symlink():
        project = _read_toml(pyproject)
        tool = project.get("tool", {})
        if not isinstance(tool, dict):
            raise ConfigurationError("pyproject.toml: tool must be a table")
        settings.update(
            _validate_table(tool.get("catch", {}), "pyproject.toml [tool.catch]")
        )
    dedicated = (
        Path(config_file) if config_file is not None else directory / "catch.toml"
    )
    if config_file is not None:
        dedicated = dedicated.expanduser().resolve(strict=False)
    if dedicated.exists() or dedicated.is_symlink():
        if config_file is not None and not dedicated.is_relative_to(directory):
            raise ConfigurationError(
                "explicit configuration must be inside repository root"
            )
        settings.update(_validate_table(_read_toml(dedicated), dedicated.name))
    elif config_file is not None:
        raise ConfigurationError("explicit configuration file does not exist")
    if overrides:
        settings.update(_validate_table(overrides, "CLI overrides"))
    try:
        return replace(CatchConfig(), **settings)
    except TypeError as exc:
        raise ConfigurationError("invalid configuration values") from exc
