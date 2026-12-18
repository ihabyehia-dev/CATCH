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
does not open files or enforce parsing budgets. Discovery also has a default 100,000-entry budget (including ignored and
non-Python entries). Set max_entries to a positive integer up to 10,000,000.
A directory that exceeds the remaining budget is not partially selected;
discovery stops with a resource-limit diagnostic. Results from already
completed directories are retained. This bounds enumerated entries, not
total source bytes, parsing time, memory usage or adversarial filesystem
behavior. Configuration files and parallel discovery remain future work.
