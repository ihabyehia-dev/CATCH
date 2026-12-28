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


def _read_bounded_utf8(path: str | Path, max_bytes: int) -> str:
    from pathlib import Path

    file_path = Path(path)
    with file_path.open("rb") as stream:
        data = stream.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError(f"File exceeds {max_bytes} byte limit: {file_path}")
    return data.decode("utf-8")


EXIT_OK = 0
EXIT_USAGE = 2
EXIT_INVALID_PATH = 3
EXIT_DIAGNOSTICS = 4


EXIT_INFRASTRUCTURE = 5

_KNOWN_SUBCOMMANDS = frozenset(
    {
        "analyze",
        "metrics",
        "run",
        "select",
        "select-run",
        "pure-select-run",
        "pure-pytest-run",
        "select-record",
        "forge",
        "sentinel",
        "mutate",
        "ai",
        "verify",
        "report",
    }
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="catch",
        description="CATCH - deterministic static Python repository analysis.",
        epilog=(
            "Quick start: run 'catch PATH' for a guided project health check, or "
            "'catch PATH --deep' to add bounded mutation testing. "
            "Run 'catch PATH --help' for quickstart options."
        ),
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
    run.add_argument(
        "--source",
        default=None,
        help="relative coverage source (default: auto-detect production code)",
    )
    run.add_argument(
        "--pytest-arg", action="append", default=[], help="pytest argument (repeatable)"
    )
    run.add_argument("--python", default="python", help="local Python executable")
    run.add_argument("--format", choices=("json", "text"), default="json")
    selection = subparsers.add_parser(
        "select", help="conservative Git impact and test selection"
    )
    selection.add_argument("path", metavar="PATH")
    selection.add_argument("--base", help="Git revision to compare with HEAD")
    selection.add_argument(
        "--mode", choices=("full", "conservative", "optimized"), default="conservative"
    )
    selection.add_argument("--format", choices=("json", "text"), default="json")
    selection.add_argument(
        "--evidence", type=Path, help="validated full-suite evidence JSON"
    )
    selected_run = subparsers.add_parser(
        "select-run", help="run selection through secure Phase 3 pipeline"
    )
    selected_run.add_argument("path", metavar="PATH")
    selected_run.add_argument("--base")
    selected_run.add_argument(
        "--mode", choices=("full", "conservative", "optimized"), default="conservative"
    )
    selected_run.add_argument("--evidence", type=Path)
    selected_run.add_argument(
        "--backend", choices=("docker", "local"), default="docker"
    )
    selected_run.add_argument("--trust-local", action="store_true")
    selected_run.add_argument(
        "--literal-audit",
        action="store_true",
        help="opt-in restricted literal-only real pytest execution (local only)",
    )
    selected_run.add_argument("--timeout", type=float, default=60.0)
    selected_run.add_argument("--format", choices=("json", "text"), default="json")
    pure = subparsers.add_parser(
        "pure-select-run",
        help="evaluate only audited literal-only test pairs (not pytest)",
    )
    pure.add_argument("path", metavar="PATH")
    pure.add_argument("--base")
    pure.add_argument("--full", action="store_true", help="evaluate all audited pairs")
    pure_pytest = subparsers.add_parser(
        "pure-pytest-run", help="opt-in real pytest for audited literal-only pairs"
    )
    pure_pytest.add_argument("path", metavar="PATH")
    pure_pytest.add_argument("--base")
    pure_pytest.add_argument("--full", action="store_true")
    pure_pytest.add_argument(
        "--trust-local", action="store_true", help="authorize local pytest execution"
    )
    pure_pytest.add_argument("--timeout", type=float, default=60.0)
    evidence_build = subparsers.add_parser(
        "select-record", help="record passing full-suite per-test coverage evidence"
    )
    evidence_build.add_argument("path", metavar="PATH")
    evidence_build.add_argument("--output", type=Path, required=True)
    evidence_build.add_argument(
        "--backend", choices=("docker", "local"), default="docker"
    )
    evidence_build.add_argument("--trust-local", action="store_true")
    evidence_build.add_argument("--format", choices=("json", "text"), default="json")
    forge = subparsers.add_parser(
        "forge",
        help="generate deterministic candidate pytest files (preview by default)",
    )
    forge.add_argument("path", metavar="PATH")
    forge.add_argument(
        "--module",
        action="append",
        default=[],
        help="repository-relative Python module (repeatable; default: all source modules)",
    )
    forge.add_argument(
        "--write",
        action="store_true",
        help="write generated files under tests/generated/",
    )
    forge.add_argument(
        "--overwrite",
        action="store_true",
        help="replace an existing generated file atomically",
    )
    forge.add_argument(
        "--validate",
        action="store_true",
        help="run written generated tests through Runtime",
    )
    forge.add_argument("--backend", choices=("docker", "local"), default="docker")
    forge.add_argument("--trust-local", action="store_true")
    forge.add_argument("--python", default="python")
    forge.add_argument("--format", choices=("text", "json"), default="text")

    sentinel = subparsers.add_parser(
        "sentinel", help="run tests and produce structured failure diagnostics"
    )
    sentinel.add_argument("path", metavar="PATH")
    sentinel.add_argument("--backend", choices=("docker", "local"), default="docker")
    sentinel.add_argument("--trust-local", action="store_true")
    sentinel.add_argument("--python", default="python")
    sentinel.add_argument("--pytest-arg", action="append", default=[])
    sentinel.add_argument("--format", choices=("text", "json"), default="text")
    sentinel.add_argument("--save", type=Path, help="atomically save JSON diagnostics")
    sentinel.add_argument(
        "--compare", type=Path, help="compare against a previous JSON report"
    )

    mutate = subparsers.add_parser(
        "mutate", help="run bounded mutation testing in disposable snapshots"
    )
    mutate.add_argument("path", metavar="PATH")
    mutate.add_argument(
        "--file",
        action="append",
        default=[],
        help="repository-relative source file (repeatable)",
    )
    mutate.add_argument("--max-mutants", type=int, default=25)
    mutate.add_argument(
        "--workers",
        type=int,
        default=1,
        help="parallel mutation workers (1-16; default: 1)",
    )
    mutate.add_argument("--max-per-file", type=int, default=10)
    mutate.add_argument(
        "--timeout", type=float, default=60.0, help="per-mutant timeout seconds"
    )
    mutate.add_argument("--backend", choices=("docker", "local"), default="docker")
    mutate.add_argument("--trust-local", action="store_true")
    mutate.add_argument("--python", default="python")
    mutate.add_argument("--pytest-arg", action="append", default=[])
    mutate.add_argument(
        "--select-tests",
        action="store_true",
        help="opt-in mutation-aware test selection with safe full-suite fallback",
    )
    mutate.add_argument("--format", choices=("text", "json"), default="text")

    ai = subparsers.add_parser(
        "ai", help="optional, unverified AI-assisted suggestions"
    )
    ai.add_argument(
        "task",
        choices=(
            "suggest-tests",
            "suggest-improvements",
            "explain-failure",
            "discover-edge-cases",
            "summarize-source",
            "analyze-mutation-survivors",
            "interpret-verification",
        ),
    )
    ai.add_argument("--provider", choices=("fake", "ollama"), default="ollama")
    ai.add_argument("--model", default="llama3.2")
    ai.add_argument("--host", default="http://127.0.0.1:11434")
    ai.add_argument("--allow-remote", action="store_true")
    ai.add_argument("--source-file", type=Path)
    ai.add_argument("--context-file", type=Path)
    ai.add_argument("--allow-source-transmission", action="store_true")
    ai.add_argument("--timeout", type=float, default=30.0)
    ai.add_argument("--format", choices=("text", "json"), default="text")

    verify = subparsers.add_parser(
        "verify",
        help="run unified verification with configurable stages and quality gates",
    )
    verify.add_argument("path", metavar="PATH")
    verify.add_argument("--backend", choices=("docker", "local"), default="docker")
    verify.add_argument("--trust-local", action="store_true")
    verify.add_argument("--python", default="python")
    verify.add_argument(
        "--source",
        default=None,
        help="relative coverage source (default: auto-detect production code)",
    )
    verify.add_argument("--pytest-arg", action="append", default=[])
    verify.add_argument("--timeout", type=float, default=300.0)
    verify.add_argument("--no-analysis", action="store_true")
    verify.add_argument("--no-discovery", action="store_true")
    verify.add_argument("--selection", action="store_true")
    verify.add_argument(
        "--selection-mode",
        choices=("full", "conservative", "optimized"),
        default="conservative",
    )
    verify.add_argument("--base")
    verify.add_argument("--evidence", type=Path)
    verify.add_argument("--no-execution", action="store_true")
    verify.add_argument("--no-diagnostics", action="store_true")
    verify.add_argument("--coverage", action="store_true")
    verify.add_argument("--mutation", action="store_true")
    verify.add_argument("--mutation-max-mutants", type=int, default=10)
    verify.add_argument("--mutation-timeout", type=float, default=60.0)
    verify.add_argument(
        "--generated-test",
        action="append",
        default=[],
        help="generated test file relative path",
    )
    verify.add_argument(
        "--ai", action="store_true", help="add optional advisory AI interpretation"
    )
    verify.add_argument("--ai-provider", choices=("fake", "ollama"), default="fake")
    verify.add_argument("--ai-model", default="llama3.2")
    verify.add_argument("--ai-host", default="http://127.0.0.1:11434")
    verify.add_argument("--max-test-failures", type=int, default=0)
    verify.add_argument("--max-collection-errors", type=int, default=0)
    verify.add_argument("--min-coverage", type=float)
    verify.add_argument("--min-mutation-score", type=float)
    verify.add_argument("--format", choices=("text", "json"), default="text")
    verify.add_argument("--report", type=Path, help="write JSON verification report")
    verify.add_argument("--html", type=Path, help="write standalone HTML report")

    report = subparsers.add_parser(
        "report", help="render a saved JSON verification report"
    )
    report.add_argument("input", type=Path, metavar="JSON_REPORT")
    report.add_argument("--format", choices=("text", "html", "json"), default="text")
    report.add_argument("--output", type=Path)
    return parser


def build_quickstart_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="catch",
        usage="%(prog)s PATH [options]",
        description=(
            "CATCH guided project health check: static analysis, tests, "
            "baseline line coverage, failure diagnostics and verification "
            "gates, with optional bounded mutation testing."
        ),
    )
    parser.add_argument("path", metavar="PATH", help="Python project directory")
    parser.add_argument(
        "--deep",
        action="store_true",
        help="also run bounded mutation testing through the existing Mutator",
    )
    parser.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="output format (default: text)",
    )
    parser.add_argument(
        "--backend",
        choices=("docker", "local"),
        default="docker",
        help="execution backend (default: docker)",
    )
    parser.add_argument(
        "--trust-local",
        action="store_true",
        help="authorize local execution of the project's tests (not a sandbox)",
    )
    parser.add_argument(
        "--python",
        default=None,
        help=(
            "Python executable for the execution backend (default: the "
            "interpreter running CATCH for local; 'python' for docker)"
        ),
    )
    parser.add_argument(
        "--pytest-arg",
        action="append",
        default=[],
        help="additional pytest argument forwarded to test execution (repeatable)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=None,
        help=(
            "execution timeout in seconds; sets both the test timeout and the "
            "mutation baseline/per-mutant timeout (defaults: 300 tests, 60 "
            "mutation)"
        ),
    )
    return parser


def _looks_like_path(value: str) -> bool:
    if value in (".", "..") or any(char.isspace() for char in value):
        return True
    if value.endswith(("/", "\\")) or any(char in value for char in "/\\:"):
        return True
    try:
        return Path(value).exists()
    except OSError:
        return False


def _is_quickstart_invocation(argv: Sequence[str]) -> bool:
    if not argv:
        return False
    first = argv[0]
    if first in _KNOWN_SUBCOMMANDS or first in ("-h", "--help", "--version"):
        return False
    if first.startswith("-"):
        return True
    return _looks_like_path(first)


def _handle_quickstart(args: argparse.Namespace) -> int:
    from catch.quickstart import (
        DEFAULT_TIMEOUT_SECONDS,
        QuickstartOptions,
        render_quickstart_text,
        run_quickstart,
    )
    from catch.runtime.backends.docker import DockerBackend
    from catch.runtime.backends.local import LocalBackend

    if args.backend == "local" and not args.trust_local:
        print("catch: error: local execution requires --trust-local", file=sys.stderr)
        return EXIT_USAGE
    backend = (
        DockerBackend(image="catch-pytest:3.12")
        if args.backend == "docker"
        else LocalBackend()
    )
    try:
        options = QuickstartOptions(
            deep=bool(args.deep),
            trusted_local=bool(args.trust_local),
            python_executable=args.python,
            timeout_seconds=(
                DEFAULT_TIMEOUT_SECONDS if args.timeout is None else args.timeout
            ),
            pytest_args=tuple(args.pytest_arg),
            # argparse defaults --timeout to None so an explicit value (even
            # 300, the implicit test default) also overrides mutation timeouts.
            mutation_timeout_seconds=args.timeout,
        )
        report = run_quickstart(backend, Path(args.path), options=options)
    except InvalidRepositoryError as exc:
        print(
            f"catch: error: {exc.message}: {_safe_text(str(exc.path))}",
            file=sys.stderr,
        )
        return EXIT_INVALID_PATH
    except ConfigurationError as exc:
        print(f"catch: error: {_safe_text(str(exc))}", file=sys.stderr)
        return EXIT_USAGE
    except KeyboardInterrupt:
        print("catch: interrupted", file=sys.stderr)
        return 130
    except (ValueError, OSError) as exc:
        print(f"catch: error: {_safe_text(str(exc))}", file=sys.stderr)
        return EXIT_USAGE
    except Exception as exc:
        print(
            "catch: error: internal failure: "
            f"{_safe_text(f'{type(exc).__name__}: {exc}')}",
            file=sys.stderr,
        )
        return EXIT_INFRASTRUCTURE
    if args.format == "json":
        print(json.dumps(report.to_dict(), indent=2, sort_keys=True, ensure_ascii=True))
    else:
        print(render_quickstart_text(report))
    return report.exit_code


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


def _handle_forge(args: argparse.Namespace) -> int:
    from catch.forge import (
        ForgeError,
        destination_status,
        generate_module,
        source_modules,
        validate_generated,
        write_generated,
    )
    from catch.lens.discovery import validate_root
    from catch.runtime.backends.docker import DockerBackend
    from catch.runtime.backends.local import LocalBackend

    if args.validate and not args.write:
        print("catch: error: --validate requires --write", file=sys.stderr)
        return EXIT_USAGE
    if args.validate and args.backend == "local" and not args.trust_local:
        print("catch: error: local execution requires --trust-local", file=sys.stderr)
        return EXIT_USAGE
    try:
        root = validate_root(Path(args.path))
    except InvalidRepositoryError as exc:
        print(
            f"catch: error: {exc.message}: {_safe_text(str(exc.path))}",
            file=sys.stderr,
        )
        return EXIT_INVALID_PATH
    try:
        modules = tuple(args.module) if args.module else source_modules(root)
        generated = []
        written: list[str] = []
        for module in modules:
            item = generate_module(root, module)
            if args.write:
                status = destination_status(root, item.destination)
                if status == "collision" and not args.overwrite:
                    raise ForgeError(
                        f"generated destination already exists: {item.destination}"
                    )
                if status == "blocked":
                    raise ForgeError("generated destination is unsafe or blocked")
                outcome = write_generated(root, item, overwrite=bool(args.overwrite))
                written.append(outcome.path)
            generated.append(item)
        validation = None
        if args.validate and written:
            backend = (
                DockerBackend(image="catch-pytest:3.12")
                if args.backend == "docker"
                else LocalBackend()
            )
            validation = validate_generated(
                backend,
                root,
                tuple(written),
                trusted_local=bool(args.trust_local),
                python_executable=args.python,
            )
    except (ForgeError, ValueError, OSError) as exc:
        print(f"catch: error: {_safe_text(str(exc))}", file=sys.stderr)
        return EXIT_DIAGNOSTICS
    payload = {
        "schema_version": 1,
        "root": ".",
        "modules": [item.to_dict() for item in generated],
        "written": written,
        "validation": validation,
    }
    if args.format == "json":
        print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=True))
    else:
        if not generated:
            print("CATCH Forge: no source modules found")
        for item in generated:
            print(
                f"CATCH Forge {item.module_path}: {len(item.candidates)} candidate(s), "
                f"{len(item.unsupported)} unsupported function(s), "
                f"destination {item.destination}"
            )
            for candidate in item.candidates:
                print(
                    f"  [{candidate.kind.value}] {candidate.test_name} "
                    f"(line {candidate.line}, review={candidate.requires_review})"
                )
            for rejected in item.unsupported:
                print(
                    f"  [unsupported] {rejected.function_name} "
                    f"(line {rejected.line}): {_safe_text(rejected.reason)}"
                )
            if not args.write:
                print(item.source_code)
        for path in written:
            print(f"wrote: {path}")
        if isinstance(validation, dict):
            counts = validation.get("counts", {})
            print(
                f"validation: complete={validation.get('report_complete')} "
                f"counts={json.dumps(counts, sort_keys=True)}"
            )
    if isinstance(validation, dict):
        counts = validation.get("counts", {})
        bad = (
            not validation.get("report_complete")
            or counts.get("failed", 0) > 0
            or counts.get("error", 0) > 0
        )
        return EXIT_DIAGNOSTICS if bad else EXIT_OK
    return EXIT_OK


def _handle_sentinel(args: argparse.Namespace) -> int:
    from catch.lens.discovery import validate_root
    from catch.sentinel import (
        compare_reports,
        ingest_pytest_result,
        load_report,
        render_text,
        write_report,
    )
    from catch.testing.pytest_adapter import run_pytest

    if args.backend == "local" and not args.trust_local:
        print("catch: error: local execution requires --trust-local", file=sys.stderr)
        return EXIT_USAGE
    try:
        root = validate_root(Path(args.path))
        from catch.runtime.backends.docker import DockerBackend
        from catch.runtime.backends.local import LocalBackend

        backend = (
            DockerBackend(image="catch-pytest:3.12")
            if args.backend == "docker"
            else LocalBackend()
        )
        result = run_pytest(
            backend,
            root,
            args=tuple(args.pytest_arg),
            trusted_local=bool(args.trust_local),
            python_executable=args.python,
        )
        report = ingest_pytest_result(result)
        payload = report.to_dict()
        if args.compare is not None:
            previous = load_report(args.compare)
            payload["comparison"] = compare_reports(previous, report)
        if args.save is not None:
            write_report(args.save, payload)
    except InvalidRepositoryError as exc:
        print(
            f"catch: error: {exc.message}: {_safe_text(str(exc.path))}",
            file=sys.stderr,
        )
        return EXIT_INVALID_PATH
    except (ValueError, OSError) as exc:
        print(f"catch: error: {_safe_text(str(exc))}", file=sys.stderr)
        return EXIT_USAGE
    if args.format == "json":
        print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=True))
    else:
        print(render_text(report))
        comparison = payload.get("comparison")
        if isinstance(comparison, dict):
            print(
                "comparison: "
                f"new={len(comparison['new'])} resolved={len(comparison['resolved'])} "
                f"persisting={len(comparison['persisting'])}"
            )
    bad = report.has_failures or not report.report_complete
    return EXIT_DIAGNOSTICS if bad else EXIT_OK


def _handle_mutate(args: argparse.Namespace) -> int:
    from catch.lens.discovery import validate_root
    from catch.mutator import run_mutation

    if args.backend == "local" and not args.trust_local:
        print("catch: error: local execution requires --trust-local", file=sys.stderr)
        return EXIT_USAGE
    try:
        root = validate_root(Path(args.path))
        from catch.runtime.backends.docker import DockerBackend
        from catch.runtime.backends.local import LocalBackend

        backend = (
            DockerBackend(image="catch-pytest:3.12")
            if args.backend == "docker"
            else LocalBackend()
        )
        report = run_mutation(
            backend,
            root,
            files=tuple(args.file) if args.file else None,
            max_mutants=args.max_mutants,
            workers=args.workers,
            max_per_file=args.max_per_file,
            timeout_seconds=args.timeout,
            trusted_local=bool(args.trust_local),
            python_executable=args.python,
            extra_args=tuple(args.pytest_arg),
            select_tests=bool(args.select_tests),
        )
    except InvalidRepositoryError as exc:
        print(
            f"catch: error: {exc.message}: {_safe_text(str(exc.path))}",
            file=sys.stderr,
        )
        return EXIT_INVALID_PATH
    except (ValueError, OSError) as exc:
        print(f"catch: error: {_safe_text(str(exc))}", file=sys.stderr)
        return EXIT_USAGE
    payload = report.to_dict()
    if args.format == "json":
        print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=True))
    else:
        print("CATCH Mutator mutation report")
        print(f"score: {report.score}")
        print(f"counts: {json.dumps(report.counts, sort_keys=True)}")
        print(f"baseline ok: {report.baseline_ok}")
        print(
            f"original preserved: {report.original_preserved}; "
            f"workspaces cleaned: {report.workspace_cleaned}"
        )
        if report.error:
            print(f"error: {_safe_text(report.error)}")
        for item in report.results:
            print(
                f"  [{item.status.value}] {item.id} {item.file}:{item.line} "
                f"{item.operator} {_safe_text(item.description)}"
            )
    if (
        not report.baseline_ok
        or report.error
        or not report.original_preserved
        or not report.workspace_cleaned
    ):
        return EXIT_DIAGNOSTICS
    return EXIT_OK


def _handle_ai(args: argparse.Namespace) -> int:
    from catch.intelligence import (
        AIProvider,
        AITask,
        FakeProvider,
        OllamaProvider,
        ProviderError,
        run_ai_task,
    )

    source_tasks = {
        "suggest-tests",
        "suggest-improvements",
        "discover-edge-cases",
        "summarize-source",
    }
    try:
        provider: AIProvider
        if args.provider == "fake":
            provider = FakeProvider()
        else:
            provider = OllamaProvider(
                model=args.model,
                host=args.host,
                allow_remote=bool(args.allow_remote),
            )
        source = (
            _read_bounded_utf8(args.source_file, 1_048_576)
            if args.source_file is not None
            else ""
        )
        context = (
            _read_bounded_utf8(args.context_file, 8_000_000)
            if args.context_file is not None
            else ""
        )
        if args.task in source_tasks and not source:
            raise ValueError("this AI task requires --source-file")
        if args.task not in source_tasks and not context:
            raise ValueError("this AI task requires --context-file with report data")
        suggestion = run_ai_task(
            AITask(args.task),
            provider,
            source=source,
            context=context,
            transmit_source=bool(args.allow_source_transmission),
            timeout_seconds=args.timeout,
        )
    except (ProviderError, ValueError, OSError) as exc:
        print(f"catch: error: {_safe_text(str(exc))}", file=sys.stderr)
        return EXIT_DIAGNOSTICS
    if args.format == "json":
        print(
            json.dumps(
                suggestion.to_dict(), indent=2, sort_keys=True, ensure_ascii=True
            )
        )
    else:
        print(f"CATCH Intelligence ({suggestion.task})")
        print("status: unverified-suggestion (never executed or applied)")
        for warning in suggestion.warnings:
            print(f"warning: {_safe_text(warning)}")
        print(
            json.dumps(suggestion.content, indent=2, sort_keys=True, ensure_ascii=True)
        )
    return EXIT_OK


def _handle_verify(args: argparse.Namespace) -> int:
    from catch.intelligence import AIProvider, FakeProvider, OllamaProvider
    from catch.report import html_report, terminal_report, write_text_file
    from catch.verify import OverallStatus, VerifyOptions, run_verification

    execution_like = (
        not args.no_execution
        or bool(args.generated_test)
        or bool(args.coverage)
        or bool(args.mutation)
    )
    if args.backend == "local" and not args.trust_local and execution_like:
        print("catch: error: local execution requires --trust-local", file=sys.stderr)
        return EXIT_USAGE
    try:
        provider: AIProvider | None = None
        if args.ai:
            provider = (
                FakeProvider()
                if args.ai_provider == "fake"
                else OllamaProvider(model=args.ai_model, host=args.ai_host)
            )
        options = VerifyOptions(
            enable_analysis=not args.no_analysis,
            enable_discovery=not args.no_discovery,
            enable_selection=bool(args.selection),
            enable_execution=not args.no_execution,
            enable_diagnostics=not args.no_diagnostics,
            enable_coverage=bool(args.coverage),
            enable_mutation=bool(args.mutation),
            enable_generated_tests=bool(args.generated_test),
            enable_ai=bool(args.ai),
            generated_tests=tuple(args.generated_test),
            selection_mode=args.selection_mode,
            base=args.base,
            evidence_path=args.evidence,
            source=args.source,
            pytest_args=tuple(args.pytest_arg),
            mutation_max_mutants=args.mutation_max_mutants,
            mutation_timeout_seconds=args.mutation_timeout,
            timeout_seconds=args.timeout,
            python_executable=args.python,
            trusted_local=bool(args.trust_local),
            max_test_failures=args.max_test_failures,
            max_collection_errors=args.max_collection_errors,
            min_coverage=args.min_coverage,
            min_mutation_score=args.min_mutation_score,
            ai_provider=provider,
        )
        root = Path(args.path)
        from catch.runtime.backends.docker import DockerBackend
        from catch.runtime.backends.local import LocalBackend

        backend = (
            DockerBackend(image="catch-pytest:3.12")
            if args.backend == "docker"
            else LocalBackend()
        )
        report = run_verification(
            backend,
            root,
            options=options,
        )
    except InvalidRepositoryError as exc:
        print(
            f"catch: error: {exc.message}: {_safe_text(str(exc.path))}",
            file=sys.stderr,
        )
        return EXIT_INVALID_PATH
    except (ValueError, OSError) as exc:
        print(f"catch: error: {_safe_text(str(exc))}", file=sys.stderr)
        return EXIT_USAGE
    payload = report.to_dict()
    try:
        if args.report is not None:
            json_text = (
                json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=True) + "\n"
            )
            write_text_file(args.report, json_text)
        if args.html is not None:
            write_text_file(args.html, html_report(payload))
    except (ValueError, OSError) as exc:
        print(f"catch: error: {_safe_text(str(exc))}", file=sys.stderr)
        return EXIT_USAGE
    if args.format == "json":
        print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=True))
    else:
        print(terminal_report(payload))
    if report.overall is OverallStatus.PASSED:
        return EXIT_OK
    if report.overall is OverallStatus.INFRASTRUCTURE_ERROR:
        return EXIT_INFRASTRUCTURE
    return EXIT_DIAGNOSTICS


def _handle_report(args: argparse.Namespace) -> int:
    from catch.report import (
        html_report,
        read_report_file,
        terminal_report,
        write_text_file,
    )

    try:
        data = read_report_file(args.input)
        if args.format == "html":
            rendered = html_report(data)
        elif args.format == "json":
            rendered = (
                json.dumps(data, indent=2, sort_keys=True, ensure_ascii=True) + "\n"
            )
        else:
            rendered = terminal_report(data) + "\n"
        if args.output is not None:
            write_text_file(args.output, rendered)
        else:
            print(rendered, end="")
    except (ValueError, OSError) as exc:
        print(f"catch: error: {_safe_text(str(exc))}", file=sys.stderr)
        return EXIT_USAGE
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    raw_args = list(sys.argv[1:] if argv is None else argv)
    if _is_quickstart_invocation(raw_args):
        return _handle_quickstart(build_quickstart_parser().parse_args(raw_args))
    parser = build_parser()
    args = parser.parse_args(raw_args)
    if args.command is None:
        parser.print_usage(sys.stderr)
        print(
            "catch: error: a command is required (try 'catch analyze PATH')",
            file=sys.stderr,
        )
        return EXIT_USAGE
    if args.command == "pure-pytest-run":
        from dataclasses import asdict

        from catch.selection.pytest_pure import run_pure_pytest

        if not args.trust_local:
            print("catch: error: --trust-local required", file=sys.stderr)
            return EXIT_USAGE
        try:
            pytest_decision = run_pure_pytest(
                Path(args.path),
                base=args.base,
                optimized=not args.full,
                timeout=args.timeout,
            )
        except (InvalidRepositoryError, ValueError, OSError) as exc:
            print(f"catch: error: {_safe_text(str(exc))}", file=sys.stderr)
            return EXIT_USAGE
        print(json.dumps(asdict(pytest_decision), indent=2, sort_keys=True))
        return EXIT_OK if pytest_decision.returncode == 0 else EXIT_DIAGNOSTICS
    new_handlers = {
        "forge": _handle_forge,
        "sentinel": _handle_sentinel,
        "mutate": _handle_mutate,
        "ai": _handle_ai,
        "verify": _handle_verify,
        "report": _handle_report,
    }
    if args.command in new_handlers:
        return new_handlers[args.command](args)
    if args.command == "pure-select-run":
        from dataclasses import asdict

        from catch.selection.pure import run_pure_selection

        try:
            pure_decision = run_pure_selection(
                Path(args.path), base=args.base, optimized=not args.full
            )
        except (InvalidRepositoryError, ValueError, OSError) as exc:
            print(f"catch: error: {_safe_text(str(exc))}", file=sys.stderr)
            return EXIT_USAGE
        print(json.dumps(asdict(pure_decision), indent=2, sort_keys=True))
        return (
            EXIT_DIAGNOSTICS
            if pure_decision.status == "fallback" or pure_decision.failed
            else EXIT_OK
        )
    if args.command == "select-record":
        from catch.pipeline import run_pipeline
        from catch.runtime.backends.docker import DockerBackend
        from catch.runtime.backends.local import LocalBackend
        from catch.selection.evidence import build_evidence, write_evidence

        if args.backend == "local" and not args.trust_local:
            print(
                "catch: error: local execution requires --trust-local", file=sys.stderr
            )
            return EXIT_USAGE
        backend = (
            DockerBackend(image="catch-pytest:3.12")
            if args.backend == "docker"
            else LocalBackend()
        )
        try:
            report = run_pipeline(
                backend, Path(args.path), trusted_local=args.trust_local
            )
            if report.coverage is None:
                raise ValueError(report.coverage_error or "Coverage unavailable")
            evidence = build_evidence(Path(args.path).resolve(), report.coverage)
            write_evidence(args.output, evidence)
        except (ValueError, OSError) as exc:
            print(f"catch: error: {_safe_text(str(exc))}", file=sys.stderr)
            return EXIT_DIAGNOSTICS
        if args.format == "json":
            print(
                json.dumps(
                    {
                        "schema_version": 1,
                        "recorded_tests": len(evidence["tests"]),
                        "output": str(args.output),
                    },
                    sort_keys=True,
                )
            )
        else:
            print(f"Recorded {len(evidence['tests'])} tests")
        return EXIT_OK
    if args.command == "select":
        from catch.selection import intelligent_select

        decision = intelligent_select(
            Path(args.path), base=args.base, mode=args.mode, evidence_path=args.evidence
        )
        selection_result = decision.selection
        if args.format == "json":
            print(
                json.dumps(
                    decision.to_dict(), indent=2, sort_keys=True, ensure_ascii=True
                )
            )
        else:
            print(f"CATCH selection: {len(selection_result.selected_tests)} test files")
            print(f"fallback full suite: {decision.evidence_status != 'valid'}")
            for reason in selection_result.reasons:
                print(f"reason: {_safe_text(reason)}")
            if selection_result.error:
                print(f"error: {_safe_text(selection_result.error)}")
        return EXIT_DIAGNOSTICS if selection_result.error else EXIT_OK
    if args.command == "select-run" and args.literal_audit:
        from dataclasses import asdict

        from catch.runtime.backends.local import LocalBackend
        from catch.selection.pytest_pure import run_pure_pytest

        if args.backend != "local" or not args.trust_local:
            print(
                "catch: error: literal audit requires --backend local --trust-local",
                file=sys.stderr,
            )
            return EXIT_USAGE
        try:
            audit = run_pure_pytest(
                Path(args.path),
                base=args.base,
                optimized=args.mode != "full",
                timeout=args.timeout,
                backend=LocalBackend(),
            )
        except (InvalidRepositoryError, ValueError, OSError) as exc:
            print(f"catch: error: {_safe_text(str(exc))}", file=sys.stderr)
            return EXIT_USAGE
        # Never silently treat an audit rejection as a successful run.
        # The caller must explicitly choose the standard full pipeline.
        payload = {
            "schema_version": 1,
            "execution_mode": "literal-audit",
            "phase3_pipeline": True,
            "audit": asdict(audit),
        }
        if args.format == "json":
            print(json.dumps(payload, indent=2, sort_keys=True))
        else:
            print(
                f"CATCH literal audit: {audit.status}; selected={len(audit.selected)}; excluded={len(audit.excluded)}"
            )
            for reason in audit.reasons:
                print(f"reason: {_safe_text(reason)}")
        return EXIT_OK if audit.returncode == 0 else EXIT_DIAGNOSTICS
    if args.command == "select-run":
        from catch.runtime.backends.docker import DockerBackend
        from catch.runtime.backends.local import LocalBackend
        from catch.selection import run_selected

        if args.backend == "local" and not args.trust_local:
            print(
                "catch: error: local execution requires --trust-local", file=sys.stderr
            )
            return EXIT_USAGE
        backend = (
            DockerBackend(image="catch-pytest:3.12")
            if args.backend == "docker"
            else LocalBackend()
        )
        try:
            decision, report = run_selected(
                backend,
                Path(args.path),
                base=args.base,
                mode=args.mode,
                evidence_path=args.evidence,
                trusted_local=args.trust_local,
            )
        except (InvalidRepositoryError, ValueError) as exc:
            print(f"catch: error: {_safe_text(str(exc))}", file=sys.stderr)
            return EXIT_USAGE
        payload = {
            "schema_version": 1,
            "selection": decision.to_dict(),
            "pipeline": report.to_dict(),
        }
        if args.format == "json":
            print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=True))
        else:
            print(
                f"CATCH selection execution: {decision.evidence_status}; selected={len(decision.selected_nodes)}"
            )
        return EXIT_OK if report.tests_passed is True else EXIT_DIAGNOSTICS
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
            pipeline_result = run_pipeline(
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
                    pipeline_result.to_dict(),
                    indent=2,
                    sort_keys=True,
                    ensure_ascii=True,
                )
            )
        else:
            print(f"CATCH pipeline: backend={pipeline_result.backend}")
            print(
                f"analysis: {'complete' if pipeline_result.analysis is not None else pipeline_result.analysis_error}"
            )
            print(
                f"coverage: {pipeline_result.coverage.percent if pipeline_result.coverage else None}%"
            )
            if (
                pipeline_result.coverage is not None
                and pipeline_result.coverage.sources
            ):
                print(
                    "coverage source: "
                    + _safe_text(", ".join(pipeline_result.coverage.sources))
                )
            print(f"tests passed: {pipeline_result.tests_passed}")
            if pipeline_result.coverage_error:
                print(f"coverage error: {_safe_text(pipeline_result.coverage_error)}")
        return (
            EXIT_OK
            if pipeline_result.complete and pipeline_result.tests_passed
            else EXIT_DIAGNOSTICS
        )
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
            control_flow_report = analyze_repository_control_flow(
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
        print(json.dumps(control_flow_report.to_dict(), indent=2, sort_keys=True))
        return (
            EXIT_DIAGNOSTICS
            if control_flow_report.diagnostics
            or any(item.diagnostics for item in control_flow_report.files)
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
