"""Deterministic Python module indexing with an explicit static source-root policy."""

from __future__ import annotations

import keyword
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import PurePosixPath
from types import MappingProxyType
from typing import Any

from catch.lens.models import Diagnostic, DiagnosticCategory, SourceFile

AUTO_SOURCE_ROOT_ORDER: tuple[str, ...] = ("src", ".")
SOURCE_ROOT_PRECEDENCE = (
    "Files are owned by the deepest configured source root. Every file is "
    "assigned to at most one source root; unresolved candidates under other "
    "roots are not created. Source-root order controls candidate ordering "
    "within a module name and auto-root order is 'src' before '.'."
)


class SourceRootOrigin(StrEnum):
    AUTO = "auto"
    EXPLICIT = "explicit"


class ModuleFileKind(StrEnum):
    MODULE = "module"
    PACKAGE_INIT = "package-init"
    NAMESPACE = "namespace"


@dataclass(frozen=True)
class ModuleIndexOptions:
    """Static indexing options; an empty tuple deliberately selects no roots."""

    source_roots: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        if self.source_roots is not None:
            if not isinstance(self.source_roots, tuple):
                raise TypeError("source_roots must be a tuple of strings or None")
            if any(not isinstance(item, str) for item in self.source_roots):
                raise TypeError("source_roots must contain only strings")


@dataclass(frozen=True)
class SourceRoot:
    path: str
    origin: SourceRootOrigin

    def to_dict(self) -> dict[str, Any]:
        return {"path": self.path, "origin": self.origin.value}


@dataclass(frozen=True)
class ModuleCandidate:
    module: str
    path: str
    source_root: str
    kind: ModuleFileKind

    def to_dict(self) -> dict[str, Any]:
        return {
            "module": self.module,
            "path": self.path,
            "source_root": self.source_root,
            "kind": self.kind.value,
        }


@dataclass(frozen=True)
class ModuleEntry:
    name: str
    candidates: tuple[ModuleCandidate, ...]

    @property
    def is_ambiguous(self) -> bool:
        return len(self.candidates) > 1

    @property
    def has_package(self) -> bool:
        return any(item.kind is ModuleFileKind.PACKAGE_INIT for item in self.candidates)

    @property
    def has_module(self) -> bool:
        return any(item.kind is ModuleFileKind.MODULE for item in self.candidates)

    @property
    def has_package_module_conflict(self) -> bool:
        return self.has_package and self.has_module

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "candidates": [item.to_dict() for item in self.candidates],
            "is_ambiguous": self.is_ambiguous,
            "has_package": self.has_package,
            "has_module": self.has_module,
            "has_package_module_conflict": self.has_package_module_conflict,
        }


@dataclass(frozen=True)
class NamespacePackage:
    """Directory-derived namespace portions, possibly shadowed by a module file."""

    name: str
    portions: tuple[ModuleCandidate, ...]
    shadowed_by: tuple[str, ...] = ()

    @property
    def is_shadowed(self) -> bool:
        return bool(self.shadowed_by)

    @property
    def is_importable(self) -> bool:
        return not self.is_shadowed

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "portions": [item.to_dict() for item in self.portions],
            "shadowed_by": list(self.shadowed_by),
            "is_importable": self.is_importable,
        }


@dataclass(frozen=True)
class ModuleIndexStatistics:
    source_roots_total: int
    files_total: int
    files_indexed: int
    files_unindexed: int
    duplicate_inputs_total: int
    module_candidates_total: int
    modules_total: int
    ambiguous_modules_total: int
    namespace_packages_total: int
    shadowed_namespace_packages_total: int
    diagnostics_total: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_roots_total": self.source_roots_total,
            "files_total": self.files_total,
            "files_indexed": self.files_indexed,
            "files_unindexed": self.files_unindexed,
            "duplicate_inputs_total": self.duplicate_inputs_total,
            "module_candidates_total": self.module_candidates_total,
            "modules_total": self.modules_total,
            "ambiguous_modules_total": self.ambiguous_modules_total,
            "namespace_packages_total": self.namespace_packages_total,
            "shadowed_namespace_packages_total": (
                self.shadowed_namespace_packages_total
            ),
            "diagnostics_total": self.diagnostics_total,
        }


def sort_diagnostics(diagnostics: Iterable[Diagnostic]) -> tuple[Diagnostic, ...]:
    """Deduplicate and deterministically sort structured diagnostics."""
    unique = set(diagnostics)
    return tuple(
        sorted(
            unique,
            key=lambda item: (
                item.path or "",
                -1 if item.line is None else item.line,
                -1 if item.column is None else item.column,
                item.category.value,
                item.message,
            ),
        )
    )


def is_valid_module_name(name: str) -> bool:
    if not name:
        return False
    return all(
        part.isidentifier() and not keyword.iskeyword(part) for part in name.split(".")
    )


def _normalize_relative(path: str) -> str | None:
    if not isinstance(path, str) or not path or "\x00" in path or "\\" in path:
        return None
    candidate = PurePosixPath(path)
    if candidate.is_absolute() or ".." in candidate.parts:
        return None
    normalized = candidate.as_posix()
    if normalized in ("", "."):
        return None
    return normalized


def _normalize_source_root(path: str) -> str | None:
    if not isinstance(path, str) or not path or "\x00" in path or "\\" in path:
        return None
    candidate = PurePosixPath(path)
    if candidate.is_absolute() or ".." in candidate.parts:
        return None
    normalized = candidate.as_posix()
    if normalized == "":
        return None
    return normalized


def _root_depth(root: str) -> int:
    return 0 if root == "." else len(PurePosixPath(root).parts)


def _join(root: str, relative: str) -> str:
    return relative if root == "." else f"{root}/{relative}"


def _in_source_root(path: str, root: str) -> bool:
    return root == "." or path.startswith(f"{root}/")


def _relative_to_root(path: str, root: str) -> str:
    return path if root == "." else path[len(root) + 1 :]


def _candidate_sort_key(
    root_order: dict[str, int], candidate: ModuleCandidate
) -> tuple[int, str]:
    return (root_order[candidate.source_root], candidate.path)


def build_module_index(
    files: Iterable[SourceFile],
    options: ModuleIndexOptions | None = None,
) -> ModuleIndex:
    """Index Python source-file inputs without reading or executing code."""
    active_options = options or ModuleIndexOptions()
    input_files = tuple(files)
    diagnostics: list[Diagnostic] = []
    seen_paths: set[str] = set()
    unique_files: list[tuple[str, SourceFile]] = []
    duplicate_inputs = 0

    for source_file in input_files:
        normalized = _normalize_relative(source_file.path)
        if normalized is None or not normalized.endswith(".py"):
            diagnostics.append(
                Diagnostic(
                    DiagnosticCategory.INVALID_SOURCE_PATH,
                    "source input is not a repository-relative Python path",
                )
            )
            continue
        if normalized in seen_paths:
            duplicate_inputs += 1
            diagnostics.append(
                Diagnostic(
                    DiagnosticCategory.DUPLICATE_INPUT,
                    "duplicate source file input ignored",
                    normalized,
                )
            )
            continue
        seen_paths.add(normalized)
        unique_files.append((normalized, source_file))
    unique_files.sort(key=lambda item: item[0])

    roots: list[SourceRoot] = []
    if active_options.source_roots is None:
        has_src_python = any(path.startswith("src/") for path, _ in unique_files)
        auto_roots = AUTO_SOURCE_ROOT_ORDER if has_src_python else (".",)
        roots = [SourceRoot(item, SourceRootOrigin.AUTO) for item in auto_roots]
    else:
        seen_roots: set[str] = set()
        for raw_root in active_options.source_roots:
            normalized_root = _normalize_source_root(raw_root)
            if normalized_root is None:
                diagnostics.append(
                    Diagnostic(
                        DiagnosticCategory.INVALID_SOURCE_ROOT,
                        "invalid repository-relative source root",
                    )
                )
                continue
            if normalized_root in seen_roots:
                diagnostics.append(
                    Diagnostic(
                        DiagnosticCategory.DUPLICATE_SOURCE_ROOT,
                        "duplicate source root ignored",
                        normalized_root,
                    )
                )
                continue
            seen_roots.add(normalized_root)
            roots.append(SourceRoot(normalized_root, SourceRootOrigin.EXPLICIT))
    root_order = {root.path: index for index, root in enumerate(roots)}
    owner_order = sorted(
        range(len(roots)), key=lambda index: (-_root_depth(roots[index].path), index)
    )

    owned: list[tuple[str, SourceFile, SourceRoot]] = []
    for normalized, source_file in unique_files:
        matching_orders = [
            order
            for order in owner_order
            if _in_source_root(normalized, roots[order].path)
        ]
        if not matching_orders:
            continue
        owned.append((normalized, source_file, roots[matching_orders[0]]))

    init_dirs: dict[str, set[str]] = {}
    for normalized, _, owner in owned:
        relative = _relative_to_root(normalized, owner.path)
        parts = relative.split("/")
        if parts[-1] == "__init__.py" and len(parts) > 1:
            init_dirs.setdefault(owner.path, set()).add("/".join(parts[:-1]))

    grouped: dict[str, list[ModuleCandidate]] = {}
    indexed_paths: set[str] = set()
    for normalized, _, owner in owned:
        relative = _relative_to_root(normalized, owner.path)
        parts = relative.split("/")
        if parts[-1] == "__init__.py":
            if len(parts) == 1:
                diagnostics.append(
                    Diagnostic(
                        DiagnosticCategory.UNSUPPORTED_SOURCE_LAYOUT,
                        "source-root __init__.py has no enclosing package name",
                        normalized,
                    )
                )
                continue
            module_parts = parts[:-1]
            kind = ModuleFileKind.PACKAGE_INIT
        else:
            module_parts = [*parts[:-1], PurePosixPath(parts[-1]).stem]
            kind = ModuleFileKind.MODULE
        module_name = ".".join(module_parts)
        if not module_parts or not is_valid_module_name(module_name):
            diagnostics.append(
                Diagnostic(
                    DiagnosticCategory.INVALID_MODULE_NAME,
                    "source file does not map to an importable dotted module name",
                    normalized,
                )
            )
            continue
        candidate = ModuleCandidate(module_name, normalized, owner.path, kind)
        grouped.setdefault(module_name, []).append(candidate)
        indexed_paths.add(normalized)

    namespace_portions: dict[str, set[tuple[str, str]]] = {}
    for normalized, _, owner in owned:
        relative = _relative_to_root(normalized, owner.path)
        parts = relative.split("/")
        directories = parts[:-1]
        root_inits = init_dirs.get(owner.path, set())
        for prefix_length in range(1, len(directories) + 1):
            directory = "/".join(directories[:prefix_length])
            if directory in root_inits:
                continue
            namespace_name = ".".join(directories[:prefix_length])
            if not is_valid_module_name(namespace_name):
                continue
            namespace_portions.setdefault(namespace_name, set()).add(
                (owner.path, _join(owner.path, directory))
            )

    modules: list[ModuleEntry] = []
    for module_name in sorted(grouped):
        candidates = tuple(
            sorted(
                set(grouped[module_name]),
                key=lambda item: _candidate_sort_key(root_order, item),
            )
        )
        entry = ModuleEntry(module_name, candidates)
        modules.append(entry)
        if entry.is_ambiguous:
            diagnostics.append(
                Diagnostic(
                    DiagnosticCategory.AMBIGUOUS_MODULE,
                    f"module {module_name!r} has {len(candidates)} candidate files",
                )
            )
        if entry.has_package_module_conflict:
            diagnostics.append(
                Diagnostic(
                    DiagnosticCategory.PACKAGE_MODULE_CONFLICT,
                    f"module {module_name!r} has package and module candidates",
                )
            )

    modules_by_name = {item.name: item for item in modules}
    namespaces: list[NamespacePackage] = []
    for namespace_name in sorted(namespace_portions):
        portions = tuple(
            sorted(
                (
                    ModuleCandidate(
                        namespace_name,
                        path,
                        source_root,
                        ModuleFileKind.NAMESPACE,
                    )
                    for source_root, path in namespace_portions[namespace_name]
                ),
                key=lambda item: _candidate_sort_key(root_order, item),
            )
        )
        existing_entry = modules_by_name.get(namespace_name)
        shadowed_by = (
            tuple(sorted({item.path for item in existing_entry.candidates}))
            if existing_entry is not None
            else ()
        )
        namespaces.append(NamespacePackage(namespace_name, portions, shadowed_by))

    all_paths = [path for path, _ in unique_files]
    unindexed_files = tuple(path for path in all_paths if path not in indexed_paths)
    sorted_diagnostics = sort_diagnostics(diagnostics)
    statistics = ModuleIndexStatistics(
        source_roots_total=len(roots),
        files_total=len(unique_files),
        files_indexed=len(indexed_paths),
        files_unindexed=len(unindexed_files),
        duplicate_inputs_total=duplicate_inputs,
        module_candidates_total=sum(len(item.candidates) for item in modules),
        modules_total=len(modules),
        ambiguous_modules_total=sum(1 for item in modules if item.is_ambiguous),
        namespace_packages_total=len(namespaces),
        shadowed_namespace_packages_total=sum(
            1 for item in namespaces if item.is_shadowed
        ),
        diagnostics_total=len(sorted_diagnostics),
    )
    return ModuleIndex(
        source_roots=tuple(roots),
        modules=tuple(modules),
        namespace_packages=tuple(namespaces),
        unindexed_files=unindexed_files,
        diagnostics=sorted_diagnostics,
        statistics=statistics,
    )


@dataclass(frozen=True)
class ModuleIndex:
    source_roots: tuple[SourceRoot, ...]
    modules: tuple[ModuleEntry, ...]
    namespace_packages: tuple[NamespacePackage, ...]
    unindexed_files: tuple[str, ...]
    diagnostics: tuple[Diagnostic, ...]
    statistics: ModuleIndexStatistics
    _modules_by_name: MappingProxyType[str, ModuleEntry] = MappingProxyType({})
    _namespaces_by_name: MappingProxyType[str, NamespacePackage] = MappingProxyType({})
    _files_by_path: MappingProxyType[str, tuple[str, ModuleFileKind]] = (
        MappingProxyType({})
    )

    def __post_init__(self) -> None:
        module_map: dict[str, ModuleEntry] = {}
        for entry in self.modules:
            if entry.name in module_map:
                raise ValueError(f"duplicate module entry: {entry.name}")
            module_map[entry.name] = entry
        namespace_map: dict[str, NamespacePackage] = {}
        for namespace in self.namespace_packages:
            if namespace.name in namespace_map:
                raise ValueError(f"duplicate namespace entry: {namespace.name}")
            namespace_map[namespace.name] = namespace
        file_map: dict[str, tuple[str, ModuleFileKind]] = {}
        for entry in self.modules:
            for candidate in entry.candidates:
                existing = file_map.get(candidate.path)
                if existing is not None and existing[0] != entry.name:
                    raise ValueError(
                        f"source path maps to multiple modules: {candidate.path}"
                    )
                file_map[candidate.path] = (entry.name, candidate.kind)
        object.__setattr__(self, "_modules_by_name", MappingProxyType(module_map))
        object.__setattr__(self, "_namespaces_by_name", MappingProxyType(namespace_map))
        object.__setattr__(self, "_files_by_path", MappingProxyType(file_map))

    @property
    def active_module_names(self) -> frozenset[str]:
        names = set(self._modules_by_name)
        names.update(
            item.name for item in self.namespace_packages if item.is_importable
        )
        return frozenset(names)

    def entry(self, name: str) -> ModuleEntry | None:
        return self._modules_by_name.get(name)

    def namespace(self, name: str) -> NamespacePackage | None:
        return self._namespaces_by_name.get(name)

    def module_for_path(self, path: str) -> tuple[str, ModuleFileKind] | None:
        return self._files_by_path.get(path)

    def is_importable(self, name: str) -> bool:
        if not is_valid_module_name(name):
            return False
        parts = name.split(".")
        for length in range(1, len(parts)):
            ancestor = ".".join(parts[:length])
            entry = self._modules_by_name.get(ancestor)
            namespace = self._namespaces_by_name.get(ancestor)
            if entry is not None:
                if not entry.has_package:
                    return False
            elif namespace is None or not namespace.is_importable:
                return False
        if name in self._modules_by_name:
            return True
        namespace = self._namespaces_by_name.get(name)
        return namespace is not None and namespace.is_importable

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_root_policy": SOURCE_ROOT_PRECEDENCE,
            "source_roots": [item.to_dict() for item in self.source_roots],
            "modules": [item.to_dict() for item in self.modules],
            "namespace_packages": [item.to_dict() for item in self.namespace_packages],
            "unindexed_files": list(self.unindexed_files),
            "diagnostics": [item.to_dict() for item in self.diagnostics],
            "statistics": self.statistics.to_dict(),
        }
