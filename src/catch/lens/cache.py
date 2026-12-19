"""Versioned, bounded, content-addressed cache for Lens syntax facts.

Cache data is untrusted JSON. Failed reads/writes are treated as cache misses.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

from catch.lens.models import ClassInfo, FunctionInfo, ImportInfo
from catch.lens.parser import ParsedFile

CACHE_VERSION = 1
MAX_CACHE_BYTES = 1_048_576
MAX_CACHE_ENTRIES = 2048


class AnalysisCache:
    """Opt-in persistent cache; source files are still safely read on every run."""

    def __init__(self, directory: Path | str) -> None:
        self.directory = Path(directory)
        self.hits = 0
        self.misses = 0

    @staticmethod
    def _key(raw: bytes, display_path: str) -> str:
        identity = json.dumps(
            [CACHE_VERSION, sys.version_info[:2], display_path],
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(identity + b"\0" + raw).hexdigest()

    def _entry(self, key: str) -> Path:
        return self.directory / (key + ".json")

    def get(self, raw: bytes, display_path: str) -> ParsedFile | None:
        key = self._key(raw, display_path)
        try:
            entry = self._entry(key)
            if entry.is_symlink() or entry.stat().st_size > MAX_CACHE_BYTES:
                raise ValueError("invalid cache entry")
            data = json.loads(entry.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or data.get("key") != key:
                raise ValueError("invalid cache key")
            payload = data["result"]
            if not isinstance(payload, dict):
                raise ValueError("invalid cache result")
            functions = tuple(FunctionInfo(**item) for item in payload["functions"])
            classes = tuple(
                ClassInfo(
                    item["name"], item["qualified_name"], item["line"],
                    item["end_line"],
                    tuple(FunctionInfo(**method) for method in item["methods"]),
                )
                for item in payload["classes"]
            )
            imports = tuple(
                ImportInfo(
                    item["module"], item["name"], item["alias"], item["level"],
                    item["line"], item["end_line"]
                )
                for item in payload["imports"]
            )
            count = payload["line_count"]
            if type(count) is not int or count < 0:
                raise ValueError("invalid line count")
            if any(type(v) is not int or v < 0 for f in functions for v in (f.line, f.end_line)):
                raise ValueError("invalid function line")
            result = ParsedFile(count, functions, classes, imports, ())
            self.hits += 1
            return result
        except (OSError, ValueError, TypeError, KeyError, UnicodeError, OverflowError):
            self.misses += 1
            return None

    def put(self, raw: bytes, display_path: str, parsed: ParsedFile) -> None:
        # Error results are intentionally not cached: permissions and other
        # environmental failures must be re-evaluated on every analysis.
        if parsed.diagnostics:
            return
        key = self._key(raw, display_path)
        payload = {
            "key": key,
            "result": {
                "line_count": parsed.line_count,
                "functions": [f.to_dict() for f in parsed.functions],
                "classes": [c.to_dict() for c in parsed.classes],
                "imports": [
                    {name: getattr(item, name) for name in
                     ("module", "name", "alias", "level", "line", "end_line")}
                    for item in parsed.imports
                ],
            },
        }
        serialized = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        if len(serialized) > MAX_CACHE_BYTES:
            return
        temporary: str | None = None
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            if self.directory.is_symlink():
                return
            # Only bounded entry counts; old entries may be evicted arbitrarily
            # without affecting correctness or deterministic public reports.
            entries = list(self.directory.glob("*.json"))
            if len(entries) >= MAX_CACHE_ENTRIES:
                for old in sorted(entries, key=lambda p: p.name)[:len(entries) - MAX_CACHE_ENTRIES + 1]:
                    old.unlink(missing_ok=True)
            with tempfile.NamedTemporaryFile(
                mode="wb", dir=self.directory, prefix=".tmp-", delete=False
            ) as stream:
                temporary = stream.name
                stream.write(serialized)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self._entry(key))
            temporary = None
        except (OSError, ValueError):
            pass
        finally:
            if temporary is not None:
                try:
                    os.unlink(temporary)
                except OSError:
                    pass
