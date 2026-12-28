# CATCH

**Code, Analysis, Testing, Coverage & Handling**

*Catch bugs before they catch you.*

[![CI](https://github.com/ihabyehia-dev/CATCH/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/ihabyehia-dev/CATCH/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.12%2B-blue)
![Status](https://img.shields.io/badge/status-early%20alpha-orange)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

CATCH is a local-first software testing and analysis platform for Python projects. It combines deterministic source analysis, controlled test execution and coverage reporting to help developers understand their code and evaluate the effectiveness of their tests.

The goal is an evidence-driven, AI-assisted testing workflow that identifies weak assertions, untested paths and meaningful defects without requiring a paid AI service.

> **Development status:** Early alpha. Phases 1–11 have implementations merged into `main`, including experimental Phase 4 test selection and Phase 5–11 Forge, Sentinel, Mutator, Intelligence, Verify and reporting. AI suggestions remain untrusted and unverified; the reporting interface is terminal/JSON/script-free HTML, not a graphical dashboard. No PyPI release is claimed.

[Capabilities](#current-capabilities) · [Quick start](#quick-start) · [Architecture](#architecture) · [Security](#security-model) · [Roadmap](#development-roadmap) · [Validation](#engineering-and-validation)

## Current capabilities

The following features are available on `main`.

| Component | Implemented capabilities |
| --- | --- |
| **Lens — source intelligence** | Deterministic Python file discovery, bounded AST parsing, typed results and repository-level analysis |
| **Dependency analysis** | Module indexing, conservative local import resolution, dependency graphs and circular dependency groups |
| **Control-flow metrics** | Static branch, exception and complexity metrics |
| **Configuration and caching** | Validated TOML configuration, ignore patterns, opt-in resource budgets and persistent syntax caching |
| **Reporting** | Text and versioned JSON reports, analysis report envelopes with SHA-256 digests |
| **Runtime — execution** | Typed execution contracts, trusted local and restricted Docker backends, bounded disposable workspace infrastructure |
| **Pytest integration** | Structured test execution and per-test results |
| **Scope — coverage** | Baseline Python line coverage, with executable, covered and missing lines per file |
| **End-to-end pipeline** | One workflow combining Lens analysis, a single instrumented pytest run and coverage results into a versioned JSON report |
| **Phase 4 — test selection** | Conservative Git impact selection, auditable literal-only optimization and fallback behavior |
| **Forge** | Deterministic candidate test generation with explicit review and optional validation |
| **Sentinel** | Structured failure diagnostics, saved reports and comparisons |
| **Mutator** | Bounded mutation testing in disposable workspace snapshots |
| **Intelligence** | Optional schema-validated, untrusted AI suggestions using fake or local Ollama providers |
| **Verify** | Unified staged verification, coverage/mutation quality gates and report output |
| **Report** | Terminal, JSON and standalone script-free HTML reporting |

Static analysis does not import or run target Python code. Runtime execution is a separate, explicit stage. Dependency analysis is available through the Python API; it is not a dedicated CLI subcommand.

## Quick start

### Requirements

- Python 3.12 or newer.
- Git to clone the repository.
- Docker and the dedicated CATCH pytest image for restricted Docker execution.

CATCH is currently distributed as source. The Python distribution is named `catch-testing`, while its import package and CLI are named `catch`. There is no published PyPI release yet.

### Installation — Windows PowerShell

```powershell
git clone https://github.com/ihabyehia-dev/CATCH.git
cd CATCH
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[runtime,dev]"
.\.venv\Scripts\catch.exe --version
.\.venv\Scripts\catch.exe --help
```

### Installation — Linux/macOS

```bash
git clone https://github.com/ihabyehia-dev/CATCH.git
cd CATCH
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[runtime,dev]"
catch --version
catch --help
```

For the examples below, use an activated environment or the installed executable. On Windows without activation, replace `catch` with `& .\.venv\Scripts\catch.exe`.

### Analyze a repository

```bash
catch analyze .
catch analyze . --format json
catch analyze . --format envelope
catch analyze . --format budget
catch metrics . --threshold 10
```

Use `--cache-dir` on the analysis or metrics commands to opt in to persistent syntax caching. Use `catch.toml`, a `[tool.catch]` section in `pyproject.toml`, or an explicit `--config` argument for project configuration.

### Run tests and collect coverage

The integrated command combines static analysis with pytest and Scope. Docker is the default backend. From the CATCH checkout, use a Linux-container Docker engine and build the allowlisted image before executing tests:

```bash
docker image inspect python:3.12-slim
docker build --pull=false -f docker/pytest.Dockerfile -t catch-pytest:3.12 .
```

If the base image is missing, obtain and review it before building. Image construction can require network access to package artifacts; test execution uses no network and does not install dependencies. See the [Docker setup guide](docs/pytest-docker.md) and [Scope setup](docs/scope.md).

```bash
catch run . --backend docker --source src --pytest-arg=-q
```

For repositories you explicitly trust, local execution is also available:

```bash
catch run . --backend local --trust-local --python python --source src
```

**Local execution runs target code directly on the host.** Use it only for trusted repositories, and provide the appropriate Python interpreter and dependencies. No project-specific dependencies are installed automatically at execution time. Adjust the example source path and pytest arguments for the target repository.

The default pipeline output is JSON. It distinguishes analysis and execution errors, whether the report is complete, and whether tests passed. Coverage collection and structured test results come from the same instrumented run, and partial results can be preserved when a stage fails. Omitting `--source` auto-detects production code (for example `src/`, root packages or top-level modules) and reports test files separately; passing `--source` always uses that explicit path.

See the [end-to-end guide](docs/end-to-end.md) for output fields, exit codes and constraints.

### Phase 5-11 CLI examples

```bash
# Preview generated candidates (no files written)
catch forge . --format json

# Write generated tests under tests/generated/ and validate them through Runtime
# Local validation executes repository code on the host.
catch forge . --write --validate --backend local --trust-local --python python

# Structured diagnostics; optionally save or compare reports
catch sentinel . --backend local --trust-local --python python --save sentinel.json
catch sentinel . --backend local --trust-local --python python --compare sentinel.json

# Bounded mutation testing in disposable snapshots (original files untouched)
catch mutate . --file calc.py --max-mutants 10 --max-per-file 5 \
  --backend local --trust-local --python python --format json

# Unified verification with coverage/mutation gates and reports
catch verify . --backend local --trust-local --python python \
  --coverage --source calc.py --min-coverage 80 \
  --mutation --mutation-max-mutants 10 --min-mutation-score 70 \
  --report verify.json --html verify.html

# Optional unverified AI suggestion; source requires explicit transmission flag
catch ai summarize-source --provider fake --source-file calc.py \
  --allow-source-transmission --format json

# Render a saved verification report
catch report verify.json --format html --output verify.html
```

Local execution is **not a sandbox** and always requires `--trust-local`.
Docker is the default backend for execution commands; Docker availability and
image setup are required for that path. The Docker tests are skipped when no
engine is available.

### Exit codes

`0` success/complete pass, `2` usage/configuration/invalid option, `3` invalid
repository path, `4` diagnostics, failed verification, incomplete report or
mutation baseline failure, `5` verification infrastructure error (for example
Git unavailable for selection). See individual command help for exact behavior.

### Inspect dependencies through Python

```python
from catch.lens import analyze_dependencies

result = analyze_dependencies(".")
print(result.graph.to_dict())
print(result.circular.cycles)
```

The graph distinguishes confirmed edges from possible edges. A detected static cycle is not, by itself, evidence of a runtime import failure. See the [dependency analysis contract](docs/lens-dependencies.md).

### Reproducible CLI demonstration (Windows PowerShell)

With CATCH installed as above, activate the virtual environment or use the explicit executable path shown in the installation section. From the CATCH checkout, create a small, separate temporary project:

```powershell
$demo = Join-Path $env:TEMP ("catch-demo-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $demo | Out-Null
'def add(a, b): return a + b' | Set-Content -Encoding ascii (Join-Path $demo "calculator.py")
@('from calculator import add', '', 'def test_add():', '    assert add(2, 3) == 5') | Set-Content -Encoding ascii (Join-Path $demo "test_calculator.py")
catch analyze $demo --format json
catch run $demo --backend docker --source . --pytest-arg=-q
```

Build the Docker image first. The example is designed to produce static source facts and one passing pytest case together with a line-coverage report. Inspect `complete`, `tests_passed`, `coverage` and `errors` in the pipeline JSON rather than treating a successful process exit as proof of code correctness. These are expected outcomes of the example, not recorded benchmark or test results. The example files are outside the CATCH checkout.

For trusted local execution, use the same installed interpreter with `--backend local --trust-local --python python` in an activated environment.

## Architecture

The current implementation separates static analysis, execution, test instrumentation and report orchestration.

```mermaid
flowchart TD
    A["Python project"] --> L["Lens: static analysis"]
    A --> P["Scope: pytest + coverage"]
    P --> R["Runtime: Docker or trusted local"]
    R --> T["Test outcomes + line coverage"]
    L --> J["Pipeline: versioned JSON report"]
    T --> J
```

| Technology | Role today |
| --- | --- |
| Python 3.12+ | Core implementation, CLI and orchestration |
| Python AST | Non-executing source analysis |
| pytest and coverage.py | Test execution, structured outcomes and baseline line coverage |
| Docker | Restricted execution backend |
| Ruff, mypy, pytest | Code quality, static typing and regression testing |
| GitHub Actions | Cross-platform continuous integration |

Rust native extensions, a hosted web API and a graphical dashboard are possible future additions. Optional local Ollama inference is supported but not guaranteed to be available or validated in every environment.

## Security model

CATCH treats test execution as more sensitive than source inspection.

- Static Lens analysis inspects repository files without executing them.
- The Docker runtime applies an image allowlist, network isolation, non-root execution, workspace access restrictions and execution resource limits.
- Docker execution uses a bounded disposable workspace snapshot that skips links and common credential/secret files by filename (defense in depth, not a content scanner). Trusted local execution does not provide the same isolation.
- The local backend requires explicit trust authorization and is not a sandbox.
- Dependency installation is not performed automatically during execution.
- Timeouts and resource restrictions reduce risk; they do not constitute a guarantee that arbitrary untrusted code is safe.

The SHA-256 analysis envelope identifies a canonical analysis report. It does not authenticate the source repository, prove that every file was analyzed or act as a cryptographic signature.

For details, consult the [security documentation](docs/security.md), [resource budget contract](docs/resource-budgets.md) and [pytest Docker guide](docs/pytest-docker.md).

## Security and honesty boundaries

- Lens and Forge candidate generation parse source statically and do not import
  or execute inspected repository modules.
- Generated candidates are **not** treated as correct merely because they pass.
  Every candidate is marked `requires_review`; `type-derived` and
  `characterization` expected values come from the current implementation rather
  than an independent specification.
- Mutation snapshots are disposable copies; original source is hash-checked
  before/after and cleanup is reported. Invalid/timed-out/error/unsupported
  mutants are excluded from the score denominator rather than counted as killed.
- AI output is untrusted advisory text: strict JSON schema validation, bounded
  size, heuristic redaction, loopback-only Ollama default, explicit remote-host
  and source-transmission authorization, redirect blocking, and no automatic
  execution or application. Prompt delimiters are not a security boundary.
- Reports escape untrusted values and HTML is script-free; report I/O enforces
  size/type/symlink checks. See [security](docs/security.md) and
  [limitations](docs/limitations.md).

---
## Phase 4 — Intelligent Test Selection & Impact Analysis
CATCH includes an experimental, safety-first intelligent test selection
workflow integrated with the Phase 3 execution infrastructure.
### Capabilities
- Git-based change detection and dependency impact analysis.
- Conservative selection decisions with deterministic reporting.
- Restricted real-pytest execution using `select-run --literal-audit`.
- Integration with the Phase 3 trusted local execution backend.
- Execution timeouts, controlled environments, and bounded output.
- Adversarial and differential tests for selection correctness.
- Reproducible benchmarks for the supported restricted subset.
### Safety guarantees and limitations
Safe test exclusion is limited to a strictly audited literal-only subset.
General pytest projects with dynamic imports, fixtures, plugins, or uncertain


dependencies are not claimed to support safe optimization. Unsupported
scenarios fall back to full execution or return explicit errors.
Trusted local execution is not a security sandbox.
### Validation
The restricted Phase 4 candidate was validated on Windows:
- 358 tests passed; 16 platform/environment-dependent tests skipped.
- Ruff passed.
- Mypy passed across 43 source files.
Synthetic benchmark results are available in
`docs/phase-4-benchmark-results.json`.
See `docs/phase-4-release-decision.md` for the release scope and limitations.

## Development roadmap

| Milestone | Status | Scope |
| --- | --- | --- |
| Phase 1 — Foundation | Merged | Python package, CLI, discovery, AST facts and typed analysis |
| Phase 2 — Source intelligence | Merged | Dependency analysis, report envelopes, control-flow metrics, resource controls and caching |
| Phase 3A — Runtime contracts | Merged | Typed and versioned execution contracts |
| Phase 3B — Execution and isolation | Merged | Local/Docker backends, snapshot preparation and security hardening |
| Phase 3C — Pytest integration | Merged | Structured test execution |
| Phase 3D — Scope coverage | Merged | Baseline Python line coverage |
| Phase 3E — Pipeline integration | Merged | Unified analysis, pytest and coverage workflow |
| Phase 4 — Intelligent test selection | Experimental on main | Conservative Git-based selection and restricted literal-only audited optimization |
| Phase 5 — Forge | Implemented | Deterministic candidate generation and optional validation |
| Phase 6 — Sentinel | Implemented | Structured diagnostics and comparisons |
| Phase 7 — Mutator | Implemented | Bounded snapshot mutation testing |
| Phase 8 — Intelligence | Implemented, optional | Untrusted schema-validated AI suggestions; live inference environment-dependent |
| Phase 9 — Verify | Implemented | Staged verification and quality gates |
| Phase 10 — Reporting | Implemented | Terminal, JSON and script-free HTML reports (not a web dashboard) |
| Phase 11 — Release readiness | Evidence documented | Benchmark and release records; no published PyPI package claimed |

Representative merged changes:

- Phase 2: [dependency graphs #11](https://github.com/ihabyehia-dev/CATCH/pull/11), [report envelopes #12](https://github.com/ihabyehia-dev/CATCH/pull/12), [metrics #15](https://github.com/ihabyehia-dev/CATCH/pull/15), [configuration #16](https://github.com/ihabyehia-dev/CATCH/pull/16), [budgets #17](https://github.com/ihabyehia-dev/CATCH/pull/17) and [cache integration #20](https://github.com/ihabyehia-dev/CATCH/pull/20).
- Phase 3: [runtime backends #22](https://github.com/ihabyehia-dev/CATCH/pull/22), [snapshot isolation #23](https://github.com/ihabyehia-dev/CATCH/pull/23), [execution contracts #24](https://github.com/ihabyehia-dev/CATCH/pull/24), [security hardening #25](https://github.com/ihabyehia-dev/CATCH/pull/25), [pytest #26](https://github.com/ihabyehia-dev/CATCH/pull/26), [Scope #27](https://github.com/ihabyehia-dev/CATCH/pull/27) and [pipeline #28](https://github.com/ihabyehia-dev/CATCH/pull/28).

Phase 4 remains deliberately restricted to its audited safe subset. See [Phase 4 release decision](docs/phase-4-release-decision.md), [Phase 5–11 acceptance](docs/phase-5-to-11-acceptance.md) and [implementation progress](docs/implementation-progress.md).

## Performance benchmark

A reproducible synthetic benchmark is implemented in
`tools/benchmark_phase5_11.py` and its measured output is checked in at
`tools/phase5-11-benchmark.json`. On the recorded Windows/Python 3.12 host
(3 iterations, local backend, synthetic 8-module fixture):

| Operation | Median / result |
| --- | --- |
| Forge generation (40 candidates, 8 modules) | ~0.0069 s; 0 unsupported; syntax valid |
| Sentinel real pytest execution + ingestion (16 tests) | ~0.345 s execution; ~0.000044 s ingest |
| FakeProvider 10 AI tasks | ~0.000139 s; deterministic |
| Mutation testing (6 mutants, 1 file) | ~2.659 s; score 100.0%; 6 killed; original preserved; workspace cleaned |
| Verify + coverage (default stages + coverage) | ~0.526 s; 100.0% line coverage; overall passed |
| HTML report render | ~0.000337 s; 21,181 bytes; no script tag |

This is a synthetic fixture measurement, not a general claim about arbitrary
repositories. Reproduce with:

```bash
python tools/benchmark_phase5_11.py --iterations 3
```

## Engineering and validation

The repository uses a typed Python package, modular components, automated regression and integration tests, documented engineering decisions and pull-request-based development.

Historical Phase 3E evidence: the Phase 3E merge ([commit `41850b4`](https://github.com/ihabyehia-dev/CATCH/commit/41850b4c49fa8408d87ce478b71f174591755799), December 23, 2026) completed [CI run #86](https://github.com/ihabyehia-dev/CATCH/actions/runs/51241882692) successfully across all four matrix jobs:

| Environment | Python 3.12 | Python 3.13 |
| --- | --- | --- |
| Ubuntu 24.04 | Passed | Passed |
| Windows | Passed | Passed |

The associated [Phase 3E PR #28](https://github.com/ihabyehia-dev/CATCH/pull/28) records 288 passing tests, six expected Windows-specific skips and a successful real Docker integration test. These are historical validation results for that milestone, not a guarantee for every future revision or environment.

Run the development checks from the repository root:

```bash
python -m ruff check .
python -m ruff format --check .
python -m mypy src
python -m pytest -q
```

For the PR29 documentation checkpoint, local validation recorded **479 passed, 16 skipped**, with Ruff and mypy passing. These results are environment-specific and do not replace CI validation for PR30. Docker-dependent tests require the appropriate runtime and image. Refer to [GitHub Actions](https://github.com/ihabyehia-dev/CATCH/actions) for current CI results, including any skips or warnings.

## Repository layout

```text
CATCH/
├── .github/workflows/   Continuous integration
├── docker/              Execution image definitions
├── docs/                Architecture, contracts and developer guides
├── src/catch/           Python implementation
├── tests/               Automated test suite
├── tools/               Development and verification utilities
├── pyproject.toml       Packaging and tooling configuration
└── LICENSE              MIT license
```

## Documentation

| Guide | Purpose |
| --- | --- |
| [Architecture](docs/architecture.md) | Source analysis design and structure |
| [Engineering decisions](docs/decisions.md) | Technical decisions and trade-offs |
| [Dependency analysis](docs/lens-dependencies.md) | Graph semantics and import resolution |
| [Control-flow metrics](docs/lens-control-flow.md) | Static metric definitions |
| [Configuration](docs/configuration.md) | Project configuration and ignore settings |
| [Resource budgets](docs/resource-budgets.md) | Analysis resource limits |
| [Pytest integration](docs/pytest-integration.md) | Test execution and reporting |
| [Docker execution](docs/pytest-docker.md) | Image preparation and execution constraints |
| [Scope coverage](docs/scope.md) | Coverage measurement and limitations |
| [End-to-end pipeline](docs/end-to-end.md) | Integrated CLI and report contract |
| [Security](docs/security.md) | Security boundaries and assumptions |
| [Development](docs/development.md) | Development workflow and checks |
| [Phase 5–11 implementation progress](docs/implementation-progress.md) | Phase-by-phase implementation evidence |
| [Phase 5–11 acceptance](docs/phase-5-to-11-acceptance.md) | Acceptance requirements and local gate evidence |
| [Final engineering report](docs/final-engineering-report.md) | Engineering and validation record |
| [Merge validation](docs/merge-validation.md) | Merge and validation caveats |
| [Distribution verification](docs/distribution-verification.md) | Packaging smoke-check workflow |
| [Limitations](docs/limitations.md) | Detailed feature and security constraints |

## Current limitations

- The current target is Python repositories using pytest.
- Coverage is baseline line coverage; branch coverage is not implemented yet.
- Running a project's tests requires the necessary dependencies to be available beforehand.
- Static metrics and coverage measurements are indicators, not proofs of correctness.
- Test selection is conservative; only the audited literal-only subset supports restricted optimization.
- Generated tests require human review; AI suggestions are untrusted advisory output and are not automatically executed.
- Mutation scores, coverage and static metrics are indicators, not correctness proofs.
- Native acceleration and a graphical dashboard are not implemented.
- Synthetic benchmark evidence exists, but it is not a general performance or production-readiness guarantee.
- No comprehensive security guarantee is made; local execution is not sandboxed.

## Vision

Passing tests do not necessarily mean software is correct. High coverage can
conceal weak assertions, untested boundaries, unexpected inputs and failure
paths. CATCH combines local AI inference with deterministic software testing
techniques in an evidence-driven workflow so developers can build tests that
detect meaningful defects.

**Don't just test whether software works. Test how it behaves when everything
goes wrong.**

## Contributing

Feedback, reproducible bug reports and engineering discussions are welcome through [GitHub Issues](https://github.com/ihabyehia-dev/CATCH/issues). See [CONTRIBUTING.md](CONTRIBUTING.md) for development and review guidance.

## License

CATCH is open source under the [MIT License](LICENSE).

Created and maintained by [Ihab Yehia](https://github.com/ihabyehia-dev).

**CATCH — Intelligent testing. Measurable quality. Developer control.**
