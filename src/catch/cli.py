"""Command line interface with stable exit codes (0, 2, 3, 4)."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from catch import __version__
from catch.config import ConfigurationError, load_config
from catch.errors import InvalidRepositoryError
from catch.lens import RepositoryAnalysis, analyze_repository
from catch.lens.budgets import analyze_repository_bounded
from catch.lens.cache import AnalysisCache
from catch.lens.envelope import AnalysisEnvelope
from catch.lens.flow_repository import analyze_repository_control_flow
from catch.lens.models import Diagnostic

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_INVALID_PATH = 3
EXIT_DIAGNOSTICS = 4


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="catch",
        description="CATCH - deterministic static Python repository analysis.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
        help="show the installed version and exit",
    )
    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")
    analyze = subparsers.add_parser("analyze", help="analyse a Python repository")
    analyze.add_argument("path", metavar="PATH", help="repository root directory")
    analyze.add_argument(
        "--format",
        choices=("text", "json", "envelope", "budget"),
        default="text",
        help="output format (default: text; envelope adds a SHA-256 report digest)",
    )
    for command in (analyze,):
        for budget in (
            "max-discovered-files",
            "max-analyzed-files",
            "max-total-bytes",
            "max-ast-nodes",
            "max-duration-seconds",
        ):
            command.add_argument("--" + budget, type=int)
        command.add_argument("--config", type=Path, help="explicit catch.toml path")
        command.add_argument("--max-file-bytes", type=int)
        command.add_argument("--max-entries", type=int)
    metrics = subparsers.add_parser(
        "metrics", help="report static branch, exception and complexity facts"
    )
    metrics.add_argument("path", metavar="PATH", help="repository root directory")
    metrics.add_argument(
        "--threshold",
        type=int,
        default=10,
        help="flag functions with complexity above this positive integer",
    )
    metrics.add_argument("--config", type=Path, help="explicit catch.toml path")
    metrics.add_argument("--max-file-bytes", type=int)
    metrics.add_argument("--max-entries", type=int)
    for command in (analyze, metrics):
        command.add_argument(
            "--cache-dir",
            type=Path,
            help="opt-in trusted persistent syntax cache outside the target repository",
        )
    run = subparsers.add_parser("run", help="run Lens, pytest, and Scope together")
    run.add_argument("path", metavar="PATH", help="repository root directory")
    run.add_argument("--backend", choices=("docker", "local"), default="docker")
    run.add_argument(
        "--trust-local", action="store_true", help="authorize local code execution"
    )
    run.add_argument("--source", default=".", help="relative coverage source")
    run.add_argument(
        "--pytest-arg", action="append", default=[], help="pytest argument (repeatable)"
    )
    run.add_argument("--python", default="python", help="local Python executable")
    run.add_argument("--format", choices=("json", "text"), default="json")
    return parser


def _safe_text(value: str) -> str:
    """Escape control characters (including terminal escapes) in untrusted text."""
    return "".join(char if char.isprintable() else ascii(char)[1:-1] for char in value)


def _format_diagnostic(diagnostic: Diagnostic) -> str:
    location = _safe_text(diagnostic.path or "<repository>")
    if diagnostic.line is not None:
        location += f":{diagnostic.line}"
        if diagnostic.column is not None:
            location += f":{diagnostic.column}"
    return (
        f"  [{diagnostic.category.value}] {location}: {_safe_text(diagnostic.message)}"
    )


def render_text(analysis: RepositoryAnalysis, display_path: str) -> str:
    stats = analysis.statistics
    lines = [
        "CATCH repository analysis",
        f"path: {_safe_text(display_path)}",
        f"files: {stats.files_total} (source: {stats.files_source}, test: {stats.files_test})",
        f"lines: {stats.lines_total}",
        f"functions: {stats.functions_total}",
        f"classes: {stats.classes_total}",
        f"imports: {stats.imports_total}",
        f"diagnostics: {stats.diagnostics_total}",
        f"skipped: {stats.skipped_paths_total}",
    ]
    lines.extend(_format_diagnostic(item) for item in analysis.diagnostics)
    for source_file in analysis.files:
        lines.extend(_format_diagnostic(item) for item in source_file.diagnostics)
    return "\n".join(lines)


def render_json(analysis: RepositoryAnalysis) -> str:
    return json.dumps(analysis.to_dict(), indent=2, sort_keys=True, ensure_ascii=True)


def main(argv: Sequence[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_usage(sys.stderr)
        print(
            "catch: error: a command is required (try 'catch analyze PATH')",
            file=sys.stderr,
        )
        return EXIT_USAGE
    if args.command == "run":
        from catch.pipeline import run_pipeline
        from catch.runtime.backends.docker import DockerBackend
        from catch.runtime.backends.local import LocalBackend

        if args.backend == "local" and not args.trust_local:
            print(
                "catch: error: local execution requires --trust-local", file=sys.stderr
            )
            return EXIT_USAGE
        try:
            backend = (
                DockerBackend(image="catch-pytest:3.12")
                if args.backend == "docker"
                else LocalBackend()
            )
            result = run_pipeline(
                backend,
                Path(args.path),
                source=args.source,
                args=tuple(args.pytest_arg),
                trusted_local=args.trust_local,
                python_executable=args.python,
            )
        except (InvalidRepositoryError, ValueError) as exc:
            print(f"catch: error: {_safe_text(str(exc))}", file=sys.stderr)
            return (
                EXIT_INVALID_PATH
                if isinstance(exc, InvalidRepositoryError)
                else EXIT_USAGE
            )
        if args.format == "json":
            print(
                json.dumps(
                    result.to_dict(), indent=2, sort_keys=True, ensure_ascii=True
                )
            )
        else:
            print(f"CATCH pipeline: backend={result.backend}")
            print(
                f"analysis: {'complete' if result.analysis is not None else result.analysis_error}"
            )
            print(f"coverage: {result.coverage.percent if result.coverage else None}%")
            print(f"tests passed: {result.tests_passed}")
            if result.coverage_error:
                print(f"coverage error: {_safe_text(result.coverage_error)}")
        return EXIT_OK if result.complete and result.tests_passed else EXIT_DIAGNOSTICS
    if args.command == "metrics" and args.threshold < 1:
        parser.error("--threshold must be positive")
    try:
        overrides = {
            key: value
            for key, value in {
                "max_file_bytes": args.max_file_bytes,
                "max_entries": args.max_entries,
                **(
                    {
                        key: getattr(args, key)
                        for key in (
                            "max_discovered_files",
                            "max_analyzed_files",
                            "max_total_bytes",
                            "max_ast_nodes",
                            "max_duration_seconds",
                        )
                    }
                    if args.command == "analyze"
                    else {}
                ),
            }.items()
            if value is not None
        }
        config = load_config(
            Path(args.path), config_file=args.config, overrides=overrides
        )
        cache = None
        if args.cache_dir is not None:
            directory = args.cache_dir.absolute()
            if directory.resolve().is_relative_to(Path(args.path).resolve()):
                raise ConfigurationError(
                    "cache directory must be outside the target repository"
                )
            if args.command == "analyze" and args.format == "budget":
                raise ConfigurationError(
                    "--cache-dir is not supported with --format budget"
                )
            cache = AnalysisCache(directory)
        if args.command == "metrics":
            report = analyze_repository_control_flow(
                Path(args.path),
                threshold=args.threshold,
                options=config.discovery_options(),
                cache=cache,
            )
        else:
            if args.format == "budget":
                bounded = analyze_repository_bounded(Path(args.path), config)
                analysis = bounded.analysis
            else:
                analysis = analyze_repository(
                    Path(args.path), options=config.discovery_options(), cache=cache
                )
    except ConfigurationError as exc:
        print(f"catch: error: {_safe_text(str(exc))}", file=sys.stderr)
        return EXIT_USAGE
    except InvalidRepositoryError as exc:
        print(
            f"catch: error: {exc.message}: {_safe_text(str(exc.path))}", file=sys.stderr
        )
        return EXIT_INVALID_PATH
    if args.command == "metrics":
        print(json.dumps(report.to_dict(), indent=2, sort_keys=True))
        return (
            EXIT_DIAGNOSTICS
            if report.diagnostics or any(item.diagnostics for item in report.files)
            else EXIT_OK
        )
    if args.format == "budget":
        print(json.dumps(bounded.to_dict(), indent=2, sort_keys=True))
        return (
            EXIT_DIAGNOSTICS
            if not bounded.complete or analysis.has_diagnostics
            else EXIT_OK
        )
    if args.format == "json":
        output = render_json(analysis)
    elif args.format == "envelope":
        output = json.dumps(
            AnalysisEnvelope.from_analysis(analysis).to_dict(),
            indent=2,
            sort_keys=True,
            ensure_ascii=True,
        )
    else:
        output = render_text(analysis, args.path)
    print(output)
    return EXIT_DIAGNOSTICS if analysis.has_diagnostics else EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
