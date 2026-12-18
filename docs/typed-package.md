# Typed package distribution

The installed catch package includes the PEP 561 py.typed marker, so downstream
type checkers can consume its inline annotations. The package's declared
console entry point is catch.cli:main; tests inspect installed metadata and
the marker through importlib.resources.

The package carries no runtime dependencies. The marker advertises inline type
information, not a guarantee that every possible runtime input is valid. The
public model contract and parser behavior are documented separately.
