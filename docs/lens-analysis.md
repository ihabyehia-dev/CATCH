# Repository analysis

Use the installed Python package from a trusted environment:

```python
from catch import analyze_repository

result = analyze_repository("/path/to/repository")
print(result.statistics.files_total)
print(result.to_dict())
```

Lens resolves the requested root, discovers files, extracts AST facts,
classifies conventional test files, aggregates statistics and returns a
RepositoryAnalysis. Paths in the result are repository-relative POSIX paths.
Root validation failures are typed exceptions; discovery and per-file
diagnostics are preserved separately. Files with errors still contribute to
the file count, and available line counts are retained. Each function is
counted once even if it is also listed as a method.

Tests are identified by test_*.py, *_test.py, conftest.py, or any parent
directory component named test, tests or testing. This is a heuristic, not
proof that pytest will collect the file. Results from an unchanged stable
tree in the same parser environment are deterministic.

DiscoveryOptions customizes directory ignore rules and the per-file size cap.
No repository code is executed. Semantic resolution, execution and AI are not
part of this change.
