"""Fail-closed selection and execution for a *literal-only* Python micro-domain.

This is deliberately NOT pytest execution. The supported assertions are evaluated
from syntax trees without importing or executing repository code. This avoids
pytest plugins, fixture hooks, dynamic imports, and ambient Python state.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path

from catch.lens.discovery import validate_root
from catch.selection.contract import audit_pure_test_contract
from catch.selection.engine import detect_changes


@dataclass(frozen=True)
class PureResult:
    status: str
    selected: tuple[str, ...]
    excluded: tuple[str, ...]
    passed: tuple[str, ...]
    failed: tuple[str, ...]
    reasons: tuple[str, ...]


def _literal(tree: ast.AST) -> object:
    if not isinstance(tree, ast.Constant) or type(tree.value) not in (
        str,
        int,
        bool,
        type(None),
    ):
        raise ValueError("Unsupported literal")
    return tree.value


def run_pure_selection(
    root: Path, *, base: str | None = None, optimized: bool = True
) -> PureResult:
    """Evaluate only audited literal-return functions and equality assertions.

    Reject unknown change sets, config changes, extra files, symlinks, unsupported
    syntax, or mismatched imports. A rejection is a request for normal full pytest,
    NOT a passing result. No repository Python code is executed.
    """
    root = validate_root(root)
    audit = audit_pure_test_contract(root)
    if not audit.eligible:
        return PureResult("fallback", (), (), (), (), audit.reasons)
    try:
        changes = detect_changes(root, base=base)
        mapping = dict(audit.test_sources)
        sources = set(mapping.values())
        changed = {change.path for change in changes}
        if not changes or any(
            change.status != "M" or change.path not in sources for change in changes
        ):
            return PureResult(
                "fallback",
                (),
                (),
                (),
                (),
                ("Only modifications to audited source files are supported",),
            )
        # Ensure the workspace contains *only* the audited Python subset. No
        # pytest config, setup hooks, additional scripts, or hidden dependencies.
        allowed = {
            "src",
            "tests",
            ".git",
            ".venv",
            "venv",
            "__pycache__",
            ".pytest_cache",
        }
        if any(item.name not in allowed for item in root.iterdir()):
            return PureResult("fallback", (), (), (), (), ("Extra workspace entries",))
        for directory in (root / "src", root / "tests"):
            if any(
                path.is_symlink() or (path.is_file() and path.suffix != ".py")
                for path in directory.rglob("*")
            ):
                return PureResult(
                    "fallback", (), (), (), (), ("Unsupported files or symlinks",)
                )
        selected = tuple(
            sorted(
                node
                for node, source in mapping.items()
                if not optimized or source in changed
            )
        )
        excluded = tuple(sorted(set(mapping) - set(selected)))
        if not selected:
            return PureResult("fallback", (), (), (), (), ("No impacted test",))
        passed: list[str] = []
        failed: list[str] = []
        for node in selected:
            test_file, _, function_name = node.partition("::")
            tree = ast.parse((root / test_file).read_text(encoding="utf-8"))
            imp, fn = tree.body
            if (
                not isinstance(imp, ast.ImportFrom)
                or not isinstance(fn, ast.FunctionDef)
                or fn.name != function_name
            ):
                raise ValueError("Audit mismatch")
            source_path = mapping[node]
            source_tree = ast.parse((root / source_path).read_text(encoding="utf-8"))
            functions = {
                item.name: item
                for item in source_tree.body
                if isinstance(item, ast.FunctionDef)
            }
            target = functions[imp.names[0].name]
            statement = target.body[0]
            assertion = fn.body[0]
            if (
                not isinstance(statement, ast.Return)
                or not isinstance(assertion, ast.Assert)
                or not isinstance(assertion.test, ast.Compare)
            ):
                raise ValueError("Audit mismatch")
            actual = _literal(statement.value) if statement.value is not None else None
            expected = _literal(assertion.test.comparators[0])
            # Python equality of supported literal types; no user-defined methods.
            (passed if actual == expected else failed).append(node)
        return PureResult(
            "optimized" if optimized else "full",
            selected,
            excluded,
            tuple(passed),
            tuple(failed),
            (),
        )
    except (
        ValueError,
        OSError,
        UnicodeError,
        SyntaxError,
        KeyError,
        IndexError,
    ) as exc:
        return PureResult(
            "fallback",
            (),
            (),
            (),
            (),
            ("Unsafe or invalid input: " + type(exc).__name__,),
        )
