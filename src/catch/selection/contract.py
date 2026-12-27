"""Fail-closed syntax audit for a deliberately tiny pure-test subset.

This is a *necessary*, not sufficient, condition for optimized execution.
It never authorizes test exclusion by itself.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ContractAudit:
    eligible: bool
    reasons: tuple[str, ...]
    test_sources: tuple[tuple[str, str], ...]


def audit_pure_test_contract(root: Path) -> ContractAudit:
    """Recognize only direct, literal, side-effect-free source/test pairs.

    Reject everything else, including arbitrary imports, fixtures, dynamic calls,
    hooks, and executable module-level statements. Does not inspect installed
    pytest plugins, so the caller MUST NOT use this alone to skip tests.
    """
    reasons: list[str] = []
    pairs: list[tuple[str, str]] = []
    src = root / "src"
    tests = root / "tests"
    if not src.is_dir() or not tests.is_dir():
        return ContractAudit(False, ("src/ and tests/ required",), ())
    if any(root.glob("conftest.py")) or any(tests.rglob("conftest.py")):
        reasons.append("pytest fixtures or collection hooks present")
    for path in sorted(root.rglob("*.py")):
        if any(part.startswith(".") for part in path.relative_to(root).parts):
            continue
        if path.is_symlink():
            reasons.append("symlinked Python source")
            continue
        if not (path.is_relative_to(src) or path.is_relative_to(tests)):
            reasons.append("Python outside src/ or tests/")
    modules: dict[str, str] = {}
    for path in sorted(src.rglob("*.py")):
        relative = path.relative_to(src)
        if len(relative.parts) != 1 or path.name == "__init__.py":
            reasons.append("nested packages unsupported")
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, SyntaxError):
            reasons.append("unreadable or invalid source")
            continue
        if not tree.body:
            reasons.append("empty source module")
            continue
        for statement in tree.body:
            if (
                not isinstance(statement, ast.FunctionDef)
                or statement.decorator_list
                or statement.args.posonlyargs
                or statement.args.args
                or statement.args.kwonlyargs
                or statement.args.vararg
                or statement.args.kwarg
                or statement.args.defaults
                or statement.args.kw_defaults
                or statement.returns is not None
                or statement.type_comment is not None
                or statement.type_params
                or len(statement.body) != 1
                or not isinstance(statement.body[0], ast.Return)
                or not isinstance(statement.body[0].value, ast.Constant)
                or type(statement.body[0].value.value)
                not in (int, str, bool, type(None))
            ):
                reasons.append("source outside literal-return function subset")
                break
        modules[path.stem] = path.relative_to(root).as_posix()
    for path in sorted(tests.rglob("*.py")):
        if path.name == "conftest.py":
            continue
        if len(path.relative_to(tests).parts) != 1 or not path.name.startswith("test_"):
            reasons.append("unsupported test layout")
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, SyntaxError):
            reasons.append("unreadable or invalid test")
            continue
        if (
            len(tree.body) != 2
            or not isinstance(tree.body[0], ast.ImportFrom)
            or tree.body[0].level
            or len(tree.body[0].names) != 1
            or tree.body[0].names[0].asname
            or tree.body[0].module not in modules
        ):
            reasons.append("test must import exactly one local source function")
            continue
        imp = tree.body[0]
        fn = tree.body[1]
        if (
            not isinstance(fn, ast.FunctionDef)
            or not fn.name.startswith("test_")
            or fn.decorator_list
            or fn.args.posonlyargs
            or fn.args.args
            or fn.args.kwonlyargs
            or fn.args.vararg
            or fn.args.kwarg
            or fn.args.defaults
            or fn.args.kw_defaults
            or fn.returns is not None
            or fn.type_comment is not None
            or fn.type_params
            or len(fn.body) != 1
            or not isinstance(fn.body[0], ast.Assert)
        ):
            reasons.append("test must contain one undecorated assertion")
            continue
        assertion = fn.body[0]
        expr = assertion.test
        if (
            not isinstance(expr, ast.Compare)
            or len(expr.ops) != 1
            or not isinstance(expr.ops[0], ast.Eq)
            or len(expr.comparators) != 1
            or not isinstance(expr.comparators[0], ast.Constant)
            or not isinstance(expr.left, ast.Call)
            or expr.left.args
            or expr.left.keywords
            or not isinstance(expr.left.func, ast.Name)
            or expr.left.func.id != imp.names[0].name
            or assertion.msg is not None
        ):
            reasons.append("test assertion outside pure-call subset")
            continue
        source_tree = ast.parse(
            (root / modules[imp.module or ""]).read_text(encoding="utf-8")
        )
        if imp.names[0].name not in {
            node.name for node in source_tree.body if isinstance(node, ast.FunctionDef)
        }:
            reasons.append("imported function missing from source")
            continue
        pairs.append(
            (
                path.relative_to(root).as_posix() + "::" + fn.name,
                modules[imp.module or ""],
            )
        )
    if not pairs:
        reasons.append("no eligible tests")
    return ContractAudit(not reasons, tuple(sorted(set(reasons))), tuple(pairs))
