# Lens Python parser

The parser is a static, per-file analysis component. It returns a frozen
ParsedFile with line count, functions, classes, imports and diagnostics.
It accepts decoded source through parse_source or a path through parse_file.

- Detect Python source encoding using PEP 263 rules, including UTF-8 BOMs.
- Use ast.parse, never import or execute target modules.
- Extract synchronous, asynchronous and nested functions, lexical qualified
  names, classes, directly defined methods, syntactic imports and source spans.
- Sort facts deterministically. Imports are one entry per imported name.
- Return categorized syntax, decoding, read, recursion and size diagnostics.
- Enforce the configurable file-size cap both before opening and on actual
  bounded reads. Default discovery options specify 2 MiB.

File reads reject symlinks, reparse points and non-regular files, check opened
file identity, and use platform-supported no-follow/nonblocking flags. When a
resolved root is supplied, the parser checks that the source lies within that
root and that its resolved path matches its discovered path. The caller is
responsible for supplying the validated root. These measures are defense in
depth for a stable tree, not a sandbox against concurrent filesystem changes.
Use a trusted installed interpreter and checkout; never run the target code
as part of analysis.

Diagnostics do not echo parser source tokens or raw filesystem exception paths.
Reports can still contain sensitive filenames and symbol names. Line counts use
splitlines semantics. Class method lists include only direct definitions; runtime
symbols and imports remain unresolved. Syntax facts alone do not establish that
a module will compile or behave correctly. Whole-tree time and memory budgets,
sandboxed execution and repository-level aggregation remain future work.
