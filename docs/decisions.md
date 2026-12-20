# Architecture decisions

These decisions describe the Phase 1 implementation and its rationale.

## ADR 0001 — Distribution name

Use catch-testing as the distribution and catch for imports and commands.
Avoid confusion with the unrelated existing package named catch. Publication
and availability of the chosen distribution name remain to be confirmed.

## ADR 0002 — Zero runtime dependencies

Use the Python standard library for Lens; development tools are optional extras.
This keeps installation and auditing simple.

## ADR 0003 — src layout and setuptools

Use src/catch, PEP 621 metadata and setuptools. Require setuptools 77 or later
for the SPDX license metadata. Install in a dedicated virtual environment;
build an independent wheel to verify the distribution.

## ADR 0004 — Frozen models and explicit JSON

Use frozen dataclasses, tuples and explicit to\_dict methods. Version the JSON
schema and make changes reviewable.

## ADR 0005 — Non-following discovery

Skip symlinks and Windows reparse points below the root. Check paths again
before reading and limit reads. This is defense in depth, not a sandbox
against adversarial concurrent modification.

## ADR 0006 — Deterministic reports

Sort paths and facts, omit timestamps and host paths from structured diagnostics.
A given tree and parser environment yields comparable output.

## ADR 0007 — Diagnostics rather than file-level exceptions

Continue past malformed files and report partial analysis with exit code 4.
Invalid roots have a separate typed error and CLI exit code.

## ADR 0008 — Syntax analysis only

Use AST parsing without importing or evaluating repository code. Dynamic
symbols, semantic validation and test execution are outside this phase.



\## ADR 0009: Optional Runtime dependencies



Status: Accepted



\### Context



Phase 3 introduces controlled test execution and coverage analysis. The core Lens package must remain lightweight and non-executing.



\### Decision



\- Runtime contracts use the Python standard library.

\- Pytest and coverage are optional runtime dependencies.

\- Runtime adapters should load optional dependencies lazily.

\- Lens must remain independent of Runtime execution.

\- Installing CATCH without runtime extras must remain supported.



\### Consequences



Users can install execution dependencies with:



&#x20;   pip install "catch-testing\[runtime]"



Static analysis remains available without these dependencies. Runtime execution and coverage implementations are pending.

