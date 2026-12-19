# CATCH Lens dependency analysis (Phase 2A)

The additive `catch.lens.analyze_dependencies(root)` Python API performs:

1. Bounded, static repository discovery and Python AST parsing (the existing Lens pipeline).
2. Deterministic module indexing with configurable source roots (`ModuleIndexOptions`).
3. Conservative repository-local import resolution.
4. Dependency graph construction from **resolved** internal imports.
5. Iterative strongly connected component (SCC) analysis and circular dependency grouping.

```python
from catch.lens import analyze_dependencies

result = analyze_dependencies(".")
print(result.circular.cycles)
print(result.graph.to_dict())
```

`result.to_dict()` is JSON-serializable and includes the original repository analysis,
module index, import resolutions, dependency graph and SCC groups. Existing
`analyze_repository` and `catch analyze` behavior and the v1 Lens schema are unchanged.

## Semantics and limits

- Nodes are statically indexed local modules and importable namespace packages.
- Confirmed graph edges represent syntactic imports whose static resolution is unambiguous.
- Ambiguous imports appear only as `possible_edges`; they do not produce confirmed cycles.
- An unresolved import means *not in the local module index*, **not** necessarily a broken import: standard-library and third-party imports are also unresolved.
- Imports of a package member may target both its package and a matching submodule.
- SCCs group mutually reachable modules. `cycles` contains cyclic SCCs (size > 1 or a self-loop), not individual simple cycle paths.
- Python execution is never used to resolve imports. Conditional imports, dynamic imports, installed packages, runtime `sys.path` changes, import hooks, and Python attribute/member bindings cannot be reliably determined by this static analysis.
- Importing an indexed module that is ambiguous may create possible edges, not confirmed edges.
- All graph outputs are deterministic and deduplicate repeated import edges.
- The SCC implementation uses explicit stacks, avoiding recursion limits on deep dependency chains.

This API does not run tests, generate AI tests, change source code, or offer a CLI
subcommand for graph analysis yet. It is an additive Phase 2A Python API.

### Conservative certainty rules

- An import **from an ambiguously indexed source module** contributes only
  `possible_edges`, even if the target module itself is unambiguous. Distinct
  files that share a module name cannot be collapsed into a confirmed importer.
- For `from pkg import member`, a matching `pkg.member` file is a **possible**
  target because `pkg` may provide `member` as an attribute. The import of
  `pkg` itself is still represented as a confirmed dependency if unambiguous.
  The resolution record retains all candidate `targets` for compatibility and
  additionally reports `possible_targets` to distinguish this uncertainty.
- `import pkg.member` is treated as a direct syntactic dependency on the
  submodule, provided its module index resolution is unambiguous.
- Cyclic SCCs consider only confirmed edges; possible edges may hide runtime
  cycles. Thus an empty `cycles` result does **not** prove a repository has no
  runtime circular imports.
