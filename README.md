<div align="center">

# CATCH

**Code, Analysis, Testing, Coverage & Handling**

### Catch bugs before they catch you.

A local-first, AI-powered software testing platform designed to generate meaningful tests, uncover hidden defects, and evaluate how software behaves when things go wrong.

![Status](https://img.shields.io/badge/status-foundation-orange)
![Python](https://img.shields.io/badge/core-Python-3776AB?logo=python&logoColor=white)
![Rust](https://img.shields.io/badge/native_engine-Rust-CE422B?logo=rust&logoColor=white)
![TypeScript](https://img.shields.io/badge/interface-TypeScript-3178C6?logo=typescript&logoColor=white)
![License](https://img.shields.io/badge/license-MIT-blue)

[Vision](#vision) · [Capabilities](#planned-capabilities) · [Architecture](#proposed-architecture) · [Roadmap](#roadmap) · [Contributing](#contributing)

</div>

> **Project status:** The Python package foundation, CLI entry point, [Lens result models](docs/lens-schema.md), [repository discovery](docs/lens-discovery.md) and [Python AST parsing](docs/lens-parser.md) are implemented, together with the [repository analysis API](docs/lens-analysis.md). Test execution, AI inference, the dashboard and native extensions remain planned. No package has been published.

## Vision

Passing tests do not necessarily mean software is correct. High coverage can conceal weak assertions, untested boundaries, unexpected inputs and failure paths.

CATCH aims to combine local AI inference with deterministic software testing techniques in a single evidence-driven workflow. Its purpose is not merely to generate more tests, but to help developers build tests that detect meaningful defects.

**Don't just test whether software works. Test how it behaves when everything goes wrong.**

## Planned capabilities

| Module | Responsibility |
| --- | --- |
| CATCH Lens | Analyze source structure, dependencies, branches and exception paths. |
| CATCH Forge | Generate targeted unit, boundary, regression and failure-path tests. |
| CATCH Runtime | Execute tests with bounded resources, timeouts and structured results. |
| CATCH Scope | Measure line and branch coverage and identify gaps. |
| CATCH Mutator | Evaluate test effectiveness against controlled code mutations. |
| CATCH Sentinel | Investigate unexpected inputs, exceptions and failure scenarios. |
| CATCH Verify | Validate generated tests, assertions and reproducibility. |
| CATCH Intelligence | Explain findings using source code and observed execution evidence. |

The first release will focus on Python repositories. Additional target languages may be considered after the core workflow is validated.

## Proposed architecture

```mermaid
flowchart TD
    UI["Dashboard / CLI"] --> CORE["Python orchestration core"]
    CORE --> LENS["Source intelligence"]
    CORE --> AI["Local AI inference"]
    CORE --> EXEC["Isolated test execution"]
    LENS --> NATIVE["Optional Rust native extensions"]
    AI --> EXEC
    EXEC --> VERIFY["Coverage / mutation / verification"]
    VERIFY --> CORE
    CORE --> DATA["SQLite results and cache"]
    CORE --> REPORT["Evidence-based reports"]
```

### Technology stack

| Layer | Proposed technology |
| --- | --- |
| Core and orchestration | Python, FastAPI |
| Native acceleration | Rust, PyO3, Maturin |
| Source analysis | Python AST; Tree-sitter where appropriate |
| Local inference | Ollama |
| Test execution | pytest, pytest-xdist |
| Property-based testing | Hypothesis |
| Coverage and mutation | coverage.py, mutmut |
| Dashboard | React, TypeScript |
| Persistence | SQLite |
| Execution isolation | Docker and additional resource and permission controls |
| Continuous integration | GitHub Actions |
| Distribution | PyPI and prebuilt native wheels where applicable |

Python will provide the initial reference implementation. Rust extensions will be introduced only for measured bottlenecks, with equivalent behavior verified against the reference implementation. The stack remains subject to evaluation.

## Testing methodology

1. Inspect repository structure and establish a baseline.
2. Identify uncovered branches, risky boundaries and exception paths.
3. Generate candidate tests grounded in source code and available specifications.
4. Execute candidates in a controlled environment and validate their behavior.
5. Measure coverage and mutation outcomes.
6. Investigate surviving mutations, weak assertions and unstable results.
7. Refine candidates within explicit execution and inference budgets.
8. Present reproducible evidence for developer review.

Generated tests must not be treated as correct merely because they pass. Failing tests may reveal real defects or invalid assumptions and require review. Coverage and mutation scores are useful signals, not proofs of correctness.

## Performance and evaluation

CATCH will prioritize **defect detection per unit of time**, rather than speed at the expense of test quality.

Planned optimization techniques include incremental analysis, dependency-aware test selection, parallel execution, content-addressed caching, bounded mutation testing and targeted AI context selection.

Performance claims will be supported by reproducible benchmarks that record hardware, model configuration, repository revision, execution budgets and tool versions.

| Evaluation dimension | Planned measurement |
| --- | --- |
| Speed | End-to-end runtime, stage latency and incremental runtime |
| Test effectiveness | Known defects detected, mutation score and branch coverage changes |
| Test validity | Executable candidates, invalid assertions and flaky outcomes |
| Resource efficiency | CPU, GPU and memory usage |
| Reliability | Repeated runs, timeout handling and recovery |
| Native acceleration | Python reference versus Rust implementation on equivalent workloads |

No performance results are available yet.

## Design principles

- **Local-first:** Aim to support local inference without mandatory paid AI APIs.
- **Evidence over speculation:** Distinguish observed results from model-generated hypotheses.
- **Developer control:** Generated tests are reviewable; production source changes are not automatically applied.
- **Secure by design:** Treat repository code and generated tests as potentially untrusted; restrict credentials, network access, filesystem access and execution resources.
- **Performance with correctness:** Optimize only after profiling and preserve behavior through regression tests.
- **Extensibility:** Separate language-specific adapters from shared orchestration and reporting.

## Roadmap

- [ ] **Foundation:** Define interfaces, result schemas, repository analysis and baseline execution.
  - [x] Typed Lens results, deterministic discovery and AST parsing.
  - [x] Repository aggregation and text/JSON analysis CLI.
  - [ ] Sandboxed baseline execution.
- [ ] **Testing intelligence:** Integrate local inference, targeted test generation and validation.
- [ ] **Verification:** Add coverage, mutation testing, property-based testing and failure analysis.
- [ ] **Performance:** Profile real workloads, implement caching and parallel execution, evaluate Rust acceleration.
- [ ] **Developer experience:** Build the CLI, dashboard and structured reporting.
- [ ] **Public beta:** Validate installation, security controls, benchmarks and documentation.
- [ ] **Stable release:** Publish supported packages and address beta feedback.

Milestones are planned, not delivery commitments.

## Getting started

CATCH requires Python 3.12 or newer. Install the development package from a trusted checkout in an isolated environment:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
catch --version
catch --help
catch analyze .
catch analyze . --format json
catch analyze . --format envelope
```

On Windows PowerShell, use `.venv\Scripts\python.exe -m pip install -e ".[dev]"` and `.venv\Scripts\catch.exe --version` without activating the environment.

The distribution is named `catch-testing`; the import package and console command are both `catch`. No package has been published to PyPI. The CLI provides version, help and repository analysis with text, versioned JSON, or a content-addressed JSON envelope. The envelope SHA-256 digest hashes the canonical serialized analysis report; it is not a hash of all source bytes and is not a security signature. Exit codes: 0 clean analysis, 2 usage error, 3 invalid path, 4 analysis completed with diagnostics. Run the installed command from a trusted working directory and pass the repository path as data.

Development checks: `python -m ruff check .`, `python -m ruff format --check .`, `python -m mypy src`, and `python -m pytest -q`. The CI matrix covers Ubuntu and Windows with Python 3.12 and 3.13.

## Documentation

- [Architecture and implemented Lens pipeline](docs/architecture.md)
- [Engineering decisions](docs/decisions.md)
- [Security boundaries and future requirements](docs/security.md)
- [Development and verification commands](docs/development.md)
- [Limitations and next steps](docs/limitations.md)

The static analysis foundation is not an automated testing engine yet. No live
AI evaluation, sandboxed test execution or performance benchmark is claimed.

## Contributing

Early architectural feedback, testing methodology discussions and reproducible use cases are welcome through [GitHub Issues](https://github.com/ihabyehia-dev/CATCH/issues).

Implementation contributions should be discussed before substantial work begins. Contribution guidelines and development setup instructions will be published as the project matures.

## License

MIT — see [LICENSE](LICENSE).

---

<div align="center">

**CATCH** · Intelligent testing. Measurable quality. Developer control.

Created by [Ihab Yehia](https://github.com/ihabyehia-dev).

</div>
