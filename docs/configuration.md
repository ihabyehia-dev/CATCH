# Phase 2C project configuration

CATCH loads optional `[tool.catch]` settings from `pyproject.toml`, then
optional root `catch.toml`, then explicit CLI overrides. Later layers win.
An explicit `--config PATH` selects an alternative TOML file within the
repository root instead of automatic `catch.toml` discovery.

Example:

```toml
[tool.catch]
ignored_directories = [".git", ".venv", "vendor"]
ignored_directory_globs = ["*.egg-info"]
ignored_files = ["*_generated.py", "fixtures/**"]
max_file_bytes = 2097152
max_entries = 100000
complexity_threshold = 10
```

`catch analyze . --max-file-bytes 1048576 --max-entries 50000`
and `catch metrics . --config catch.toml` are supported.

Python API: `from catch.config import CatchConfig, load_config`;
pass `load_config(root).discovery_options()` to Lens APIs.

**Current scope:** File and directory ignores and existing discovery/read
limits are wired into the CLI. Complexity threshold is stored in the typed
configuration, but the `metrics --threshold` CLI argument remains the
authoritative threshold for this PR. The optional global budget settings
are validated but **not enforced yet**; that requires Phase 2C-B.
Caching is not implemented. TOML configuration is read locally, without
executing target repository code. Configuration files are limited to 1 MiB.
