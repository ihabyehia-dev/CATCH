# Phase 2B: control-flow and complexity facts

CATCH Lens analyzes Python syntax **without executing target code**. Use:

```bash
catch metrics PATH --threshold 10
```

The command emits deterministic JSON with repository-relative paths, per-file
facts and function complexity, a module complexity score, and parse diagnostics.
Exit codes match `catch analyze`: 0 success, 2 invalid CLI input,
3 invalid root, 4 diagnostics. The positive threshold defaults to 10; a
function is flagged only when its score **exceeds** the threshold.

Python API:

```python
from catch.lens import analyze_control_flow, analyze_repository_control_flow

source = "def f(x):\n    return 1 if x else 0\n"
facts = analyze_control_flow(source, threshold=2)
assert facts.functions[0].complexity == 2
report = analyze_repository_control_flow(".", threshold=10)
print(report.to_dict())
```

## Counting convention

Cyclomatic complexity begins at **1** per function, including async functions,
and for the module. Each `if`, `for`, `async for`, `while`,
`except`/`except*`, conditional expression and comprehension generator/filter
adds one. Boolean `and`/`or` adds one for each operand beyond the first.
`match` adds one per case beyond the first; guarded cases add one each.
`else`, `finally`, `raise`, `try` itself and `match` with one case
do not add complexity. This is a documented syntactic convention, **not**
execution-path enumeration, cognitive complexity or branch coverage.

Facts include kinds, positions and lexical owner names. Exception handlers
are marked `bare`, `broad` (literal `Exception`/`BaseException`) or
`typed`. These are heuristic syntax classifications: aliases and exception
inheritance are not resolved. Raises are marked explicit or re-raise.
Nested functions have independent scores. Decorators and defaults are attributed
to the enclosing scope; lambda bodies are not scored. No control-flow graph,
data-flow tracking, exception propagation proof, or reachability analysis is
implemented. Line spans come from Python AST positions; explicit `else`
and `finally` keyword tokens do not have their own AST location, so reported
positions refer to the first statement of those suites.

The pre-existing `catch analyze --format json` and envelope report schema v1
are unchanged. `catch metrics` is a separate schema-v1 report and is **not**
included in the existing envelope digest. Repository mode uses the same
discovery and bounded file-read policy as Lens; there is still no whole-repo
CPU/memory/byte budget. See [security](security.md) and
[limitations](limitations.md).
