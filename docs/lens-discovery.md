# Lens repository discovery

`catch.lens.discover_python_files(Path(...), DiscoveryOptions())` validates an
existing root, resolves it to an absolute directory and returns a sorted tuple
of regular Python file paths, skipped link paths and structured diagnostics.

Discovery does not read or execute source contents. The suffix is exactly
`.py`; notebooks, stubs, other languages and special filesystem entries are
not collected. Default ignored directory names include version control,
virtual environments, dependency folders, caches and build output. The
`*.egg-info` directory glob is also ignored. Both rules are configurable and
only apply below the specified root.

Symbolic links and Windows reparse points, including junctions, are skipped
and reported, regardless of whether their target is inside the root. The
user-selected root itself is resolved deliberately. Directory and file path
checks provide defense in depth for a stable checkout: discovery is not a
filesystem sandbox and cannot guarantee containment during malicious
concurrent filesystem changes, through mounts or against hard links.

Invalid roots raise a typed InvalidRepositoryError; inaccessible entries and
directories instead produce diagnostics. Messages do not expose raw
filesystem exception paths. Relative path strings and diagnostics are sorted.
The option max_file_bytes is reserved for the subsequent parser; discovery
does not open files or enforce parsing budgets. Whole-tree resource limits,
configuration files and parallel discovery are future work.
