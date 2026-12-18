# Lens result schema (version 1)

The Lens model layer is implemented. Repository discovery, parsing, aggregation
and CLI analysis are not yet implemented in this change.

The public model types are available under `catch.lens`. They are frozen
dataclasses with immutable tuples for collections; `to_dict()` returns fresh
JSON-compatible dictionaries and lists. No source code is executed by the
models.

| Type | Meaning |
| --- | --- |
| Diagnostic | Category, message, optional path and source position |
| ImportInfo | One syntactic import name and alias, with lexical relative level |
| FunctionInfo | Lexical qualified name, source span and async flag |
| ClassInfo | Class name, source span and direct method facts |
| SourceFile | Relative path, file classification, facts and diagnostics |
| RepositoryStatistics | Aggregate counters from the analysis producer |
| RepositoryAnalysis | Files, skipped paths, diagnostics, statistics and schema version |

The top-level JSON keys are schema_version, root, files, skipped_paths,
diagnostics and statistics. The future analyzer will use repository-relative
POSIX paths and the constant root ".". The models themselves do not verify
filesystem paths, resolve imports, or validate aggregate counters; those are
responsibilities of the producer.

An import's qualified_name preserves relative dots and its bound_name denotes
the lexical name or alias (for a wildcard import, "*" denotes unknown bindings).
Line numbers represent parser-provided source positions. The presence of
diagnostics at either the repository or file level marks an incomplete analysis.

Breaking changes to the serialized structure require a schema-version decision.
