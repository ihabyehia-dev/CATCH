"""Conservative, repository-local static import resolution."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from catch.lens.models import (
    Diagnostic,
    DiagnosticCategory,
    ImportInfo,
    RepositoryAnalysis,
)
from catch.lens.modules import (
    ModuleFileKind,
    ModuleIndex,
    is_valid_module_name,
    sort_diagnostics,
)


class ImportResolutionStatus(StrEnum):
    RESOLVED = "resolved"
    AMBIGUOUS = "ambiguous"
    UNRESOLVED = "unresolved"
    INVALID_RELATIVE = "invalid-relative"


class ImportResolutionReason(StrEnum):
    RESOLVED = "resolved-local-module"
    AMBIGUOUS_CANDIDATES = "ambiguous-candidates"
    AMBIGUOUS_ANCESTOR = "ambiguous-ancestor"
    NOT_IN_MODULE_INDEX = "not-in-module-index"
    ANCESTOR_NOT_PACKAGE = "ancestor-not-package"
    INVALID_RELATIVE_OUTSIDE_PACKAGE = "invalid-relative-outside-package"
    INVALID_IMPORT_TARGET = "invalid-import-target"


@dataclass(frozen=True)
class _NameResolution:
    exists: bool
    importable: bool
    own_ambiguous: bool
    ancestor_ambiguous: bool
    reason: ImportResolutionReason

    @property
    def ambiguous(self) -> bool:
        return self.own_ambiguous or self.ancestor_ambiguous


@dataclass(frozen=True)
class ImportResolution:
    """Resolution status and repository-local targets for one syntactic import."""

    path: str
    importer: str
    module: str
    name: str | None
    alias: str | None
    level: int
    line: int
    end_line: int
    status: ImportResolutionStatus
    reason: ImportResolutionReason
    targets: tuple[str, ...] = ()
    ambiguous_targets: tuple[str, ...] = ()
    possible_targets: tuple[str, ...] = ()

    @property
    def requested(self) -> str:
        return ImportInfo(
            self.module, self.name, self.alias, self.level, self.line, self.end_line
        ).qualified_name

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "importer": self.importer,
            "module": self.module,
            "name": self.name,
            "alias": self.alias,
            "level": self.level,
            "line": self.line,
            "end_line": self.end_line,
            "requested": self.requested,
            "status": self.status.value,
            "reason": self.reason.value,
            "targets": list(self.targets),
            "ambiguous_targets": list(self.ambiguous_targets),
            "possible_targets": list(self.possible_targets),
        }


@dataclass(frozen=True)
class ImportResolutionStatistics:
    imports_total: int
    resolved_total: int
    ambiguous_total: int
    unresolved_total: int
    invalid_relative_total: int
    targets_total: int
    ambiguous_targets_total: int
    imports_from_unindexed_files: int
    unindexed_files_total: int
    diagnostics_total: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "imports_total": self.imports_total,
            "resolved_total": self.resolved_total,
            "ambiguous_total": self.ambiguous_total,
            "unresolved_total": self.unresolved_total,
            "invalid_relative_total": self.invalid_relative_total,
            "targets_total": self.targets_total,
            "ambiguous_targets_total": self.ambiguous_targets_total,
            "imports_from_unindexed_files": self.imports_from_unindexed_files,
            "unindexed_files_total": self.unindexed_files_total,
            "diagnostics_total": self.diagnostics_total,
        }


@dataclass(frozen=True)
class ImportResolutionResult:
    resolutions: tuple[ImportResolution, ...]
    unindexed_files: tuple[str, ...]
    diagnostics: tuple[Diagnostic, ...]
    statistics: ImportResolutionStatistics

    def for_path(self, path: str) -> tuple[ImportResolution, ...]:
        return tuple(item for item in self.resolutions if item.path == path)

    def to_dict(self) -> dict[str, Any]:
        return {
            "resolutions": [item.to_dict() for item in self.resolutions],
            "unindexed_files": list(self.unindexed_files),
            "diagnostics": [item.to_dict() for item in self.diagnostics],
            "statistics": self.statistics.to_dict(),
        }


def _resolve_name(name: str, index: ModuleIndex) -> _NameResolution:
    if not is_valid_module_name(name):
        return _NameResolution(
            False,
            False,
            False,
            False,
            ImportResolutionReason.INVALID_IMPORT_TARGET,
        )
    parts = name.split(".")
    ancestor_ambiguous = False
    for length in range(1, len(parts)):
        ancestor = ".".join(parts[:length])
        entry = index.entry(ancestor)
        namespace = index.namespace(ancestor)
        if entry is not None:
            if entry.is_ambiguous or entry.has_package_module_conflict:
                ancestor_ambiguous = True
            if not entry.has_package:
                return _NameResolution(
                    False,
                    False,
                    False,
                    ancestor_ambiguous,
                    ImportResolutionReason.ANCESTOR_NOT_PACKAGE,
                )
        elif namespace is None or not namespace.is_importable:
            return _NameResolution(
                False,
                False,
                False,
                ancestor_ambiguous,
                ImportResolutionReason.NOT_IN_MODULE_INDEX,
            )
    entry = index.entry(name)
    if entry is not None:
        own_ambiguous = entry.is_ambiguous or entry.has_package_module_conflict
        if own_ambiguous:
            reason = ImportResolutionReason.AMBIGUOUS_CANDIDATES
        elif ancestor_ambiguous:
            reason = ImportResolutionReason.AMBIGUOUS_ANCESTOR
        else:
            reason = ImportResolutionReason.RESOLVED
        return _NameResolution(True, True, own_ambiguous, ancestor_ambiguous, reason)
    namespace = index.namespace(name)
    if namespace is not None and namespace.is_importable:
        reason = (
            ImportResolutionReason.AMBIGUOUS_ANCESTOR
            if ancestor_ambiguous
            else ImportResolutionReason.RESOLVED
        )
        return _NameResolution(True, True, False, ancestor_ambiguous, reason)
    return _NameResolution(
        False,
        False,
        False,
        ancestor_ambiguous,
        ImportResolutionReason.NOT_IN_MODULE_INDEX,
    )


def _package_parts(importer: str, importer_kind: ModuleFileKind) -> tuple[str, ...]:
    parts = tuple(importer.split("."))
    if importer_kind is ModuleFileKind.PACKAGE_INIT:
        return parts
    return parts[:-1]


def _resolution(
    info: ImportInfo,
    *,
    path: str,
    importer: str,
    status: ImportResolutionStatus,
    reason: ImportResolutionReason,
    targets: tuple[str, ...] = (),
    ambiguous_targets: tuple[str, ...] = (),
    possible_targets: tuple[str, ...] = (),
) -> ImportResolution:
    return ImportResolution(
        path=path,
        importer=importer,
        module=info.module,
        name=info.name,
        alias=info.alias,
        level=info.level,
        line=info.line,
        end_line=info.end_line,
        status=status,
        reason=reason,
        targets=targets,
        ambiguous_targets=ambiguous_targets,
        possible_targets=possible_targets,
    )


def resolve_import(
    info: ImportInfo,
    *,
    path: str,
    importer: str,
    importer_kind: ModuleFileKind,
    index: ModuleIndex,
) -> ImportResolution:
    """Resolve one import using only the module index; no runtime path is used."""
    if info.level < 0:
        return _resolution(
            info,
            path=path,
            importer=importer,
            status=ImportResolutionStatus.INVALID_RELATIVE,
            reason=ImportResolutionReason.INVALID_RELATIVE_OUTSIDE_PACKAGE,
        )
    if info.level > 0:
        package_parts = _package_parts(importer, importer_kind)
        if not package_parts or info.level > len(package_parts):
            return _resolution(
                info,
                path=path,
                importer=importer,
                status=ImportResolutionStatus.INVALID_RELATIVE,
                reason=ImportResolutionReason.INVALID_RELATIVE_OUTSIDE_PACKAGE,
            )
        keep = len(package_parts) - (info.level - 1)
        base_parts = list(package_parts[:keep])
        if info.module:
            if not is_valid_module_name(info.module):
                return _resolution(
                    info,
                    path=path,
                    importer=importer,
                    status=ImportResolutionStatus.UNRESOLVED,
                    reason=ImportResolutionReason.INVALID_IMPORT_TARGET,
                )
            base_parts.extend(info.module.split("."))
        base = ".".join(base_parts)
    else:
        base = info.module
        if not is_valid_module_name(base):
            return _resolution(
                info,
                path=path,
                importer=importer,
                status=ImportResolutionStatus.UNRESOLVED,
                reason=ImportResolutionReason.INVALID_IMPORT_TARGET,
            )

    base_resolution = _resolve_name(base, index)
    if not base_resolution.importable:
        return _resolution(
            info,
            path=path,
            importer=importer,
            status=ImportResolutionStatus.UNRESOLVED,
            reason=base_resolution.reason,
        )

    resolved_targets: dict[str, _NameResolution] = {base: base_resolution}
    possible_targets: set[str] = set()
    if info.name is not None and info.name != "*" and is_valid_module_name(info.name):
        candidate_name = f"{base}.{info.name}"
        candidate_resolution = _resolve_name(candidate_name, index)
        if candidate_resolution.importable:
            resolved_targets[candidate_name] = candidate_resolution
            # `from pkg import member` can bind a package attribute instead
            # of importing the same-named submodule. Do not claim certainty.
            possible_targets.add(candidate_name)

    ambiguous_targets = tuple(
        sorted(
            name
            for name, resolution in resolved_targets.items()
            if resolution.ambiguous
        )
    )
    targets = tuple(sorted(resolved_targets))
    if ambiguous_targets:
        own_ambiguous = any(
            resolution.own_ambiguous for resolution in resolved_targets.values()
        )
        reason = (
            ImportResolutionReason.AMBIGUOUS_CANDIDATES
            if own_ambiguous
            else ImportResolutionReason.AMBIGUOUS_ANCESTOR
        )
        return _resolution(
            info,
            path=path,
            importer=importer,
            status=ImportResolutionStatus.AMBIGUOUS,
            reason=reason,
            targets=targets,
            ambiguous_targets=ambiguous_targets,
            possible_targets=tuple(sorted(possible_targets)),
        )
    return _resolution(
        info,
        path=path,
        importer=importer,
        status=ImportResolutionStatus.RESOLVED,
        reason=ImportResolutionReason.RESOLVED,
        targets=targets,
        possible_targets=tuple(sorted(possible_targets)),
    )


def resolve_imports(
    analysis: RepositoryAnalysis, index: ModuleIndex
) -> ImportResolutionResult:
    """Resolve imports for indexed files while preserving original import facts."""
    resolutions: list[ImportResolution] = []
    diagnostics: list[Diagnostic] = []
    unindexed_files = set(index.unindexed_files)
    imports_from_unindexed_files = 0

    for source_file in analysis.files:
        mapping = index.module_for_path(source_file.path)
        if mapping is None:
            unindexed_files.add(source_file.path)
            imports_from_unindexed_files += len(source_file.imports)
            continue
        importer, importer_kind = mapping
        for info in source_file.imports:
            resolution = resolve_import(
                info,
                path=source_file.path,
                importer=importer,
                importer_kind=importer_kind,
                index=index,
            )
            resolutions.append(resolution)
            if (
                resolution.status is ImportResolutionStatus.INVALID_RELATIVE
                and resolution.reason
                is ImportResolutionReason.INVALID_RELATIVE_OUTSIDE_PACKAGE
            ):
                diagnostics.append(
                    Diagnostic(
                        DiagnosticCategory.INVALID_RELATIVE_IMPORT,
                        "relative import goes beyond the importing package",
                        source_file.path,
                        info.line,
                    )
                )

    resolutions.sort(
        key=lambda item: (
            item.path,
            item.line,
            item.end_line,
            item.module,
            item.name or "",
            item.alias or "",
            item.level,
        )
    )
    sorted_resolutions = tuple(resolutions)
    sorted_diagnostics = sort_diagnostics(diagnostics)
    sorted_unindexed = tuple(sorted(unindexed_files))
    statuses = [item.status for item in sorted_resolutions]
    statistics = ImportResolutionStatistics(
        imports_total=len(sorted_resolutions),
        resolved_total=statuses.count(ImportResolutionStatus.RESOLVED),
        ambiguous_total=statuses.count(ImportResolutionStatus.AMBIGUOUS),
        unresolved_total=statuses.count(ImportResolutionStatus.UNRESOLVED),
        invalid_relative_total=statuses.count(ImportResolutionStatus.INVALID_RELATIVE),
        targets_total=sum(len(item.targets) for item in sorted_resolutions),
        ambiguous_targets_total=sum(
            len(item.ambiguous_targets) for item in sorted_resolutions
        ),
        imports_from_unindexed_files=imports_from_unindexed_files,
        unindexed_files_total=len(sorted_unindexed),
        diagnostics_total=len(sorted_diagnostics),
    )
    return ImportResolutionResult(
        sorted_resolutions,
        sorted_unindexed,
        sorted_diagnostics,
        statistics,
    )
