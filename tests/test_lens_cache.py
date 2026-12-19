"""Regression coverage for persistent Lens syntax caching."""

from __future__ import annotations

import json

from catch.lens.cache import AnalysisCache
from catch.lens.parser import parse_source


def test_cache_roundtrip_preserves_control_flow(tmp_path):
    source = "def sample(x):\n    if x:\n        return 1\n    return 0\n"
    parsed = parse_source(source, display_path="sample.py")
    cache = AnalysisCache(tmp_path / "cache")
    cache.put(source.encode(), "sample.py", parsed)

    restored = cache.get(source.encode(), "sample.py")

    assert restored == parsed
    assert cache.hits == 1
    assert cache.misses == 0


def test_cache_invalidates_changed_source(tmp_path):
    cache = AnalysisCache(tmp_path / "cache")
    original = b"def sample():\n    return 1\n"
    modified = b"def sample():\n    return 2\n"
    cache.put(
        original, "sample.py", parse_source(original.decode(), display_path="sample.py")
    )

    assert cache.get(modified, "sample.py") is None
    assert cache.misses == 1


def test_cache_rejects_corrupt_control_flow(tmp_path):
    cache = AnalysisCache(tmp_path / "cache")
    raw = b"def sample():\n    pass\n"
    cache.put(raw, "sample.py", parse_source(raw.decode(), display_path="sample.py"))
    entry = cache._entry(cache._key(raw, "sample.py"))
    payload = json.loads(entry.read_text(encoding="utf-8"))
    payload["result"]["control_flow"] = {"facts": "invalid"}
    entry.write_text(json.dumps(payload), encoding="utf-8")

    assert cache.get(raw, "sample.py") is None
    assert cache.misses == 1
