"""Phase 2D integration regression tests."""

from catch.cli import main
from catch.lens.analyzer import analyze_repository
from catch.lens.cache import AnalysisCache
from catch.lens.flow_repository import analyze_repository_control_flow


def test_cache_shared_between_reports(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    source = root / "app.py"
    source.write_text("def f(x):\n    if x:\n        return 1\n", encoding="utf-8")
    expected = analyze_repository(root)
    metrics = analyze_repository_control_flow(root, threshold=1)
    cache = AnalysisCache(tmp_path / "cache")
    assert analyze_repository(root, cache=cache) == expected
    assert cache.misses == 1
    with monkeypatch.context() as patch:

        def unexpected(*args, **kwargs):
            raise AssertionError("warm cache must not parse")

        patch.setattr("catch.lens.parser.parse_source", unexpected)
        assert analyze_repository(root, cache=cache) == expected
        assert (
            analyze_repository_control_flow(root, threshold=1, cache=cache) == metrics
        )
    assert cache.hits == 2
    source.write_text("x = 1\n", encoding="utf-8")
    assert analyze_repository(root, cache=cache) == analyze_repository(root)
    assert cache.misses == 2


def test_cli_cache_reports_identical(tmp_path, capsys):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "app.py").write_text("x = 1\n", encoding="utf-8")
    cache = tmp_path / "cache"
    for args in (
        ["analyze", str(root), "--format", "envelope"],
        ["metrics", str(root)],
    ):
        assert main(args) == 0
        expected = capsys.readouterr().out
        for _ in range(2):
            assert main([*args, "--cache-dir", str(cache)]) == 0
            assert capsys.readouterr().out == expected
    assert list(cache.glob("*.json"))
    assert (
        main(["analyze", str(root), "--format", "budget", "--cache-dir", str(cache)])
        == 2
    )
    assert main(["metrics", str(root), "--cache-dir", str(root / "cache")]) == 2


def test_corrupt_cache_and_source_errors(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    source = root / "app.py"
    source.write_text("x = 1\n", encoding="utf-8")
    cache = AnalysisCache(tmp_path / "cache")
    expected = analyze_repository(root, cache=cache)
    next(cache.directory.glob("*.json")).write_text("{", encoding="utf-8")
    assert analyze_repository(root, cache=cache) == expected
    source.write_text("def broken(:\n", encoding="utf-8")
    assert analyze_repository(root, cache=cache) == analyze_repository(root)
    assert analyze_repository(root, cache=cache).has_diagnostics
    assert cache.hits == 0
