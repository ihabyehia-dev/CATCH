"""Deterministic, static-only generation of candidate pytest tests.

Forge never imports or executes inspected source.  Expected values come from
explicit doctest-style contracts or from a restricted, side-effect-free
interpreter over the function body, so implementation-derived candidates are
clearly labelled ``characterization``/``type-derived`` and marked for review.
"""

from __future__ import annotations

import ast
import hashlib
import math
import os
import posixpath
import re
import stat
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from catch.forge.models import (
    GeneratedModule,
    TestCandidate,
    TestKind,
    UnsupportedFunction,
)
from catch.lens.discovery import validate_root
from catch.lens.parser import decode_source

MAX_SOURCE_BYTES = 1_048_576
MAX_GENERATED_PER_MODULE = 200
_ALLOWED_EXCEPTIONS = frozenset(
    {
        "AssertionError",
        "IndexError",
        "KeyError",
        "NotImplementedError",
        "RuntimeError",
        "TypeError",
        "ValueError",
        "ZeroDivisionError",
    }
)
_SCALAR_ANNOTATIONS = frozenset({"bool", "float", "int", "str"})
_SAMPLES: dict[str, tuple[Any, ...]] = {
    "bool": (True, False),
    "int": (0, 1, -1, 2),
    "float": (0.0, 1.5, -1.25),
    "str": ("", "a", "abc"),
}


class ForgeError(ValueError):
    """Raised for invalid Forge requests or unsafe destinations."""


class _Unsupported(Exception):
    pass


class _InputError(Exception):
    pass


class _Raised(Exception):
    def __init__(self, type_name: str, message: str | None = None) -> None:
        super().__init__(type_name)
        self.type_name = type_name
        self.message = message


def _safe_module_path(value: str) -> str:
    normalized = value.replace("\\", "/")
    if (
        not normalized
        or normalized.startswith("/")
        or ":" in normalized
        or any(part in ("", ".", "..") for part in normalized.split("/"))
    ):
        raise ForgeError("Module path must be a safe repository-relative path")
    if not normalized.endswith(".py"):
        raise ForgeError("Forge only supports Python (.py) modules")
    return normalized


def _read_source(root: Path, module_path: str, max_bytes: int) -> str:
    relative = _safe_module_path(module_path)
    path = root / relative
    try:
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or path.resolve(strict=True) != path:
            raise ForgeError("Module path is a link or escapes the repository")
        if not path.is_relative_to(root) or not stat.S_ISREG(info.st_mode):
            raise ForgeError("Module path is not a regular repository file")
        if info.st_size > max_bytes:
            raise ForgeError(f"Source exceeds the {max_bytes} byte limit")
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(path, flags)
        try:
            opened = os.fstat(fd)
            if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(info, opened):
                raise ForgeError("Module changed while opening")
            with os.fdopen(fd, "rb", closefd=False) as stream:
                raw = stream.read(max_bytes + 1)
        finally:
            os.close(fd)
    except ForgeError:
        raise
    except (OSError, RuntimeError, ValueError) as exc:
        raise ForgeError("Module source could not be read safely") from exc
    if len(raw) > max_bytes:
        raise ForgeError(f"Source exceeds the {max_bytes} byte limit")
    text, diagnostic = decode_source(raw)
    if text is None:
        raise ForgeError(
            diagnostic.message if diagnostic else "Source could not decode"
        )
    return text


def default_destination(module_path: str) -> str:
    """Return the deterministic, controlled generated-test destination."""
    relative = _safe_module_path(module_path)
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", relative[:-3]).strip("_").lower() or "module"
    return f"tests/generated/test_{slug}_generated.py"


def _annotation_kind(node: ast.expr | None) -> tuple[str, bool] | None:
    """Return (scalar type, optional) for a supported annotation."""
    if node is None:
        return None
    if isinstance(node, ast.Name) and node.id in _SCALAR_ANNOTATIONS:
        return node.id, False
    if (
        isinstance(node, ast.Subscript)
        and isinstance(node.value, ast.Name)
        and isinstance(node.slice, ast.Name)
        and node.value.id == "Optional"
        and node.slice.id in _SCALAR_ANNOTATIONS
    ):
        return node.slice.id, True
    if (
        isinstance(node, ast.Subscript)
        and isinstance(node.value, ast.Name)
        and node.value.id == "Union"
        and isinstance(node.slice, ast.Tuple)
    ):
        items = node.slice.elts
        names = [item.id for item in items if isinstance(item, ast.Name)]
        if len(names) == len(items) and len(names) == 2 and "None" in names:
            other = names[0] if names[1] == "None" else names[1]
            if other in _SCALAR_ANNOTATIONS:
                return other, True
    if (
        isinstance(node, ast.BinOp)
        and isinstance(node.op, ast.BitOr)
        and isinstance(node.left, ast.Name)
        and isinstance(node.right, ast.Constant)
        and node.right.value is None
        and node.left.id in _SCALAR_ANNOTATIONS
    ):
        return node.left.id, True
    return None


def _literal(node: ast.expr) -> tuple[bool, Any]:
    try:
        value = ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return False, None
    if isinstance(value, (int, float, str, bool, type(None))):
        if isinstance(value, float) and not math.isfinite(value):
            return False, None
        return True, value
    return False, None


def _safe_repr(value: Any) -> str:
    if value is None:
        return "None"
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, (int, float, str)):
        return repr(value)
    if isinstance(value, (list, tuple)):
        inner = ", ".join(_safe_repr(item) for item in value)
        if isinstance(value, list):
            return f"[{inner}]"
        if len(value) == 1:
            return f"({inner},)"
        return f"({inner})"
    raise _Unsupported("value type is not renderable")


def _eval_expr(node: ast.expr, env: dict[str, Any]) -> Any:
    if isinstance(node, ast.Constant):
        value = node.value
        if isinstance(value, (int, float, str, bool, type(None))):
            if isinstance(value, float) and not math.isfinite(value):
                raise _Unsupported("non-finite float constant")
            return value
        raise _Unsupported("unsupported constant type")
    if isinstance(node, ast.Name):
        if node.id in env:
            return env[node.id]
        raise _Unsupported(f"global name '{node.id}' is outside the pure subset")
    if isinstance(node, ast.UnaryOp):
        value = _eval_expr(node.operand, env)
        try:
            if isinstance(node.op, ast.Not):
                return not value
            if isinstance(node.op, ast.USub):
                return -value
            if isinstance(node.op, ast.UAdd):
                return +value
        except TypeError as exc:
            raise _InputError from exc
        raise _Unsupported("unsupported unary operator")
    if isinstance(node, ast.BinOp):
        left = _eval_expr(node.left, env)
        right = _eval_expr(node.right, env)
        try:
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                return left / right
            if isinstance(node.op, ast.FloorDiv):
                return left // right
            if isinstance(node.op, ast.Mod):
                return left % right
        except ZeroDivisionError as exc:
            raise _Raised("ZeroDivisionError") from exc
        except TypeError as exc:
            raise _InputError from exc
        raise _Unsupported("arithmetic operator outside the pure subset")
    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            result: Any = True
            for item in node.values:
                result = _eval_expr(item, env)
                if not result:
                    return result
            return result
        if isinstance(node.op, ast.Or):
            result = False
            for item in node.values:
                result = _eval_expr(item, env)
                if result:
                    return result
            return result
        raise _Unsupported("boolean operator outside the pure subset")
    if isinstance(node, ast.Compare):
        left = _eval_expr(node.left, env)
        for operator, comparator in zip(node.ops, node.comparators, strict=True):
            right = _eval_expr(comparator, env)
            try:
                if isinstance(operator, ast.Eq):
                    outcome = left == right
                elif isinstance(operator, ast.NotEq):
                    outcome = left != right
                elif isinstance(operator, ast.Lt):
                    outcome = left < right
                elif isinstance(operator, ast.LtE):
                    outcome = left <= right
                elif isinstance(operator, ast.Gt):
                    outcome = left > right
                elif isinstance(operator, ast.GtE):
                    outcome = left >= right
                elif isinstance(operator, ast.In):
                    outcome = left in right
                elif isinstance(operator, ast.NotIn):
                    outcome = left not in right
                elif isinstance(operator, ast.Is):
                    outcome = left is right
                elif isinstance(operator, ast.IsNot):
                    outcome = left is not right
                else:
                    raise _Unsupported("comparison operator outside the pure subset")
            except TypeError as exc:
                raise _InputError from exc
            if not outcome:
                return False
            left = right
        return True
    if isinstance(node, ast.IfExp):
        return _eval_expr(node.body if _eval_expr(node.test, env) else node.orelse, env)
    if isinstance(node, ast.List):
        return [_eval_expr(item, env) for item in node.elts]
    if isinstance(node, ast.Tuple):
        return tuple(_eval_expr(item, env) for item in node.elts)
    raise _Unsupported(f"expression '{type(node).__name__}' outside the pure subset")


def _exception_name(node: ast.expr) -> str:
    if isinstance(node, ast.Name) and node.id in _ALLOWED_EXCEPTIONS:
        return node.id
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in _ALLOWED_EXCEPTIONS
        and not node.keywords
    ):
        return node.func.id
    raise _Unsupported("exception type outside the supported subset")


def _run_block(
    statements: list[ast.stmt], env: dict[str, Any], depth: int = 0
) -> tuple[bool, Any]:
    if depth > 64:
        raise _Unsupported("statement nesting exceeds the supported limit")
    for statement in statements:
        if isinstance(statement, ast.Pass):
            continue
        if isinstance(statement, ast.Assign):
            if len(statement.targets) != 1 or not isinstance(
                statement.targets[0], ast.Name
            ):
                raise _Unsupported("only simple local assignments are supported")
            env[statement.targets[0].id] = _eval_expr(statement.value, env)
            continue
        if isinstance(statement, ast.Return):
            return True, (
                None if statement.value is None else _eval_expr(statement.value, env)
            )
        if isinstance(statement, ast.Raise):
            if statement.exc is None or statement.cause is not None:
                raise _Unsupported("bare or chained raise is outside the subset")
            name = _exception_name(statement.exc)
            message: str | None = None
            if isinstance(statement.exc, ast.Call):
                if len(statement.exc.args) > 1:
                    raise _Unsupported("exception with multiple arguments")
                if statement.exc.args:
                    value = _eval_expr(statement.exc.args[0], env)
                    if not isinstance(value, str):
                        raise _Unsupported("exception message must be a string")
                    message = value
            raise _Raised(name, message)
        if isinstance(statement, ast.If):
            branch = (
                statement.body if _eval_expr(statement.test, env) else statement.orelse
            )
            returned, value = _run_block(branch, env, depth + 1)
            if returned:
                return True, value
            continue
        raise _Unsupported(f"statement '{type(statement).__name__}' outside the subset")
    return False, None


def _interpret(function: ast.FunctionDef, values: tuple[Any, ...]) -> tuple[bool, Any]:
    env = {
        param.arg: value
        for param, value in zip(function.args.args, values, strict=True)
    }
    try:
        returned, result = _run_block(list(function.body), env)
    except _Raised as raised:
        if raised.message is None:
            return False, ("raise", raised.type_name)
        return False, ("raise", raised.type_name, raised.message)
    except (ZeroDivisionError, TypeError, ValueError, KeyError, IndexError) as exc:
        return False, ("raise", type(exc).__name__)
    if not returned:
        return True, None
    return True, result


def _is_raise(outcome: tuple[bool, Any]) -> tuple[bool, str, str | None]:
    ok, value = outcome
    if ok or not isinstance(value, tuple) or not value or value[0] != "raise":
        return False, "", None
    name = value[1]
    message = value[2] if len(value) > 2 and isinstance(value[2], str) else None
    return True, name if isinstance(name, str) else "RuntimeError", message


def _comparison_constants(function: ast.FunctionDef) -> dict[str, list[Any]]:
    constants: dict[str, list[Any]] = {}
    for node in ast.walk(function):
        if not isinstance(node, ast.Compare):
            continue
        terms = [node.left, *node.comparators]
        names = [item.id for item in terms if isinstance(item, ast.Name)]
        for term in terms:
            ok, value = _literal(term)
            if not ok:
                continue
            for name in names:
                bucket = constants.setdefault(name, [])
                if value not in bucket:
                    bucket.append(value)
    return constants


@dataclass(frozen=True)
class _ParamPlan:
    name: str
    values: tuple[Any, ...]
    default: Any = None
    has_default: bool = False


def _plan_params(
    function: ast.FunctionDef,
    constants: dict[str, list[Any]],
) -> tuple[tuple[_ParamPlan, ...], str]:
    args = function.args
    if args.vararg or args.kwarg or args.kwonlyargs:
        raise _Unsupported("varargs, kwargs and keyword-only parameters")
    defaults = list(args.defaults)
    required_count = len(args.args) - len(defaults)
    plans: list[_ParamPlan] = []
    for index, param in enumerate(args.args):
        has_default = index >= required_count
        default: Any = None
        default_ok = False
        if has_default:
            default_ok, default = _literal(defaults[index - required_count])
            if not default_ok:
                raise _Unsupported("non-literal default value")
        annotation = _annotation_kind(param.annotation)
        if annotation is not None:
            kind, optional = annotation
            ordered: list[Any] = []
            if optional:
                ordered.append(None)
            if default_ok and default not in ordered:
                ordered.append(default)
            for sample in _SAMPLES[kind]:
                if sample not in ordered:
                    ordered.append(sample)
            values = tuple(ordered[:6])
        elif default_ok:
            ordered = [default]
            for item in constants.get(param.arg, []):
                ordered.append(item)
                if isinstance(item, int) and not isinstance(item, bool):
                    ordered.extend([item - 1, item + 1])
            if isinstance(default, bool):
                ordered.append(not default)
            elif isinstance(default, int):
                ordered.extend([default - 1, default + 1, 0])
            elif isinstance(default, float):
                ordered.extend([default - 1.0, default + 1.0, 0.0])
            elif isinstance(default, str):
                ordered.extend(["", default + "a", "a"])
            deduped: list[Any] = []
            for item in ordered:
                if item not in deduped:
                    deduped.append(item)
            values = tuple(deduped[:6])
        else:
            found = constants.get(param.arg, [])
            ordered = []
            for item in found:
                ordered.append(item)
                if isinstance(item, int) and not isinstance(item, bool):
                    ordered.extend([item - 1, item + 1])
            deduped = []
            for item in ordered:
                if item not in deduped:
                    deduped.append(item)
            values = tuple(deduped[:6])
        if not values:
            raise _Unsupported(
                f"parameter '{param.arg}' has no supported annotation, default or "
                "literal comparison boundary"
            )
        plans.append(_ParamPlan(param.arg, values, default, has_default))
    if not plans:
        return (), ""
    return tuple(plans), ""


def _input_cases(plans: tuple[_ParamPlan, ...]) -> list[tuple[Any, ...]]:
    if not plans:
        return [()]
    baseline = [plan.values[0] for plan in plans]
    cases: list[tuple[Any, ...]] = [tuple(baseline)]
    for index, plan in enumerate(plans):
        for value in plan.values[1:]:
            candidate = list(baseline)
            candidate[index] = value
            item = tuple(candidate)
            if item not in cases:
                cases.append(item)
    return cases[:12]


def _call_source(function_name: str, values: tuple[Any, ...]) -> str:
    rendered = ", ".join(_safe_repr(value) for value in values)
    return f"_target.{function_name}({rendered})"


def _candidate_code(
    test_name: str,
    function_name: str,
    values: tuple[Any, ...],
    outcome: tuple[bool, Any],
) -> tuple[str, bool]:
    call = _call_source(function_name, values)
    raised, name, message = _is_raise(outcome)
    if raised:
        lines = [
            f"def {test_name}() -> None:",
            f"    with pytest.raises({name}):",
            f"        {call}",
        ]
        if message is not None:
            lines = [
                f"def {test_name}() -> None:",
                f"    with pytest.raises({name}) as exc_info:",
                f"        {call}",
                "    assert str(exc_info.value) == " + _safe_repr(message),
            ]
        return "\n".join(lines), True
    expected = outcome[1]
    if isinstance(expected, float) and not math.isfinite(expected):
        raise _Unsupported("non-finite result")
    if expected is None:
        code = (
            f"def {test_name}() -> None:\n"
            f"    result = {call}\n"
            "    assert result is None"
        )
        return code, False
    _safe_repr(expected)
    code = (
        f"def {test_name}() -> None:\n"
        f"    result = {call}\n"
        f"    assert result == {_safe_repr(expected)}"
    )
    return code, False


@dataclass(frozen=True)
class _Contract:
    values: tuple[Any, ...]
    expected: Any


def _docstring_examples(
    function: ast.FunctionDef, function_name: str
) -> tuple[tuple[_Contract, ...], tuple[str, ...]]:
    doc = ast.get_docstring(function, clean=False)
    if not doc or ">>>" not in doc:
        return (), ()
    lines = doc.splitlines()
    contracts: list[_Contract] = []
    problems: list[str] = []
    index = 0
    while index < len(lines):
        stripped = lines[index].strip()
        if not stripped.startswith(">>> "):
            index += 1
            continue
        source = stripped[4:].strip()
        index += 1
        expected_lines: list[str] = []
        while index < len(lines):
            following = lines[index].strip()
            if not following:
                break
            if following.startswith(">>> "):
                break
            expected_lines.append(following)
            index += 1
        if not expected_lines:
            problems.append("doctest example has no expected output")
            continue
        try:
            expression = ast.parse(source, mode="eval").body
            if (
                not isinstance(expression, ast.Call)
                or not isinstance(expression.func, ast.Name)
                or expression.func.id != function_name
                or expression.keywords
            ):
                raise ValueError
            values: list[Any] = []
            for argument in expression.args:
                ok, value = _literal(argument)
                if not ok:
                    raise ValueError
                values.append(value)
            expected_source = "\n".join(expected_lines)
            expected_tree = ast.parse(expected_source, mode="eval").body
            ok, expected = _literal(expected_tree)
            if not ok:
                raise ValueError
            contracts.append(_Contract(tuple(values), expected))
        except (SyntaxError, ValueError):
            problems.append("unsupported doctest example syntax")
    return tuple(contracts), tuple(sorted(set(problems)))


@dataclass(frozen=True)
class _Prepared:
    name: str
    qualified: str
    line: int
    kind: TestKind
    cases: tuple[tuple[tuple[Any, ...], tuple[bool, Any]], ...]
    reason: str
    unsupported: tuple[str, ...] = ()


def _prepare_function(
    function: ast.FunctionDef,
) -> tuple[_Prepared | None, UnsupportedFunction | None]:
    module = ""
    name = function.name
    qualified = name
    reasons: list[str] = []
    if isinstance(function, ast.AsyncFunctionDef) or function.decorator_list:
        reasons.append("decorated and async functions are not supported")
    args = function.args
    if args.vararg or args.kwarg or args.kwonlyargs:
        reasons.append("varargs, kwargs and keyword-only parameters are unsupported")
    if reasons:
        return None, UnsupportedFunction(
            module, name, function.lineno, "; ".join(reasons)
        )
    arity = len(args.args)
    contracts, problems = _docstring_examples(function, name)
    if contracts:
        cases: list[tuple[tuple[Any, ...], tuple[bool, Any]]] = []
        for contract in contracts:
            if len(contract.values) != arity:
                problems = (*problems, "doctest argument count mismatch")
                continue
            cases.append((contract.values, (True, contract.expected)))
        if cases:
            prepared = _Prepared(
                name=name,
                qualified=qualified,
                line=function.lineno,
                kind=TestKind.CONTRACT,
                cases=tuple(cases),
                reason="expected values taken from explicit docstring examples",
                unsupported=problems,
            )
            return prepared, None
    if problems:
        return None, UnsupportedFunction(
            module, name, function.lineno, "; ".join(sorted(set(problems)))
        )
    constants = _comparison_constants(function)
    try:
        plans, _ = _plan_params(function, constants)
    except _Unsupported as exc:
        return None, UnsupportedFunction(module, name, function.lineno, str(exc))
    typed = all(_annotation_kind(param.annotation) is not None for param in args.args)
    kind = TestKind.TYPE_DERIVED if typed and args.args else TestKind.CHARACTERIZATION
    cases = []
    skipped_reason = ""
    for values in _input_cases(plans):
        try:
            outcome = _interpret(function, values)
        except _Unsupported as exc:
            skipped_reason = str(exc)
            break
        except _InputError:
            continue
        cases.append((values, outcome))
    if not cases:
        reason = skipped_reason or "no supported oracle inputs produced a result"
        return None, UnsupportedFunction(module, name, function.lineno, reason)
    reason = (
        "inputs from parameter annotations; expected values interpreted from the "
        "restricted pure body (review before treating as specification)"
        if kind is TestKind.TYPE_DERIVED
        else "inputs from defaults/comparison boundaries; expected values interpreted "
        "from the restricted pure body (characterization; review required)"
    )
    return (
        _Prepared(name, qualified, function.lineno, kind, tuple(cases), reason),
        None,
    )


def _header(destination: str, module_path: str, load_name: str) -> str:
    dest_parent = PurePosixPath(destination).parent
    rel = PurePosixPath(posixpath.relpath(module_path, dest_parent.as_posix()))
    parents = 0
    parts = list(rel.parts)
    while parts and parts[0] == "..":
        parents += 1
        parts.pop(0)
    if not parts:
        raise ForgeError("Cannot compute target source path from destination")
    base = (
        f"Path(__file__).resolve().parents[{parents}]"
        if parents
        else "Path(__file__).resolve().parent"
    )
    path_expr = " / ".join([base, *(repr(part) for part in parts)])
    return (
        '"""Generated by CATCH Forge. Do not edit blindly; review changes."""\n\n'
        "from __future__ import annotations\n\n"
        "import importlib.util\n"
        "from pathlib import Path\n"
        "from typing import Any\n\n"
        "import pytest\n\n"
        f"_TARGET_PATH = {path_expr}\n\n\n"
        "def _load_target() -> Any:\n"
        f"    spec = importlib.util.spec_from_file_location({load_name!r}, _TARGET_PATH)\n"
        "    if spec is None or spec.loader is None:\n"
        '        raise RuntimeError("Cannot load target module")\n'
        "    module = importlib.util.module_from_spec(spec)\n"
        "    spec.loader.exec_module(module)\n"
        "    return module\n\n\n"
        "_target = _load_target()\n"
    )


def _generate_one(
    root: Path,
    module_path: str,
    destination: str,
    source_text: str,
    tree: ast.Module,
) -> GeneratedModule:
    source_hash = hashlib.sha256(source_text.encode("utf-8")).hexdigest()
    candidates: list[TestCandidate] = []
    unsupported: list[UnsupportedFunction] = []
    functions = [
        item
        for item in tree.body
        if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef)
    ]
    used_names: set[str] = set()
    for node in functions:
        if isinstance(node, ast.AsyncFunctionDef):
            unsupported.append(
                UnsupportedFunction(
                    module_path,
                    node.name,
                    node.lineno,
                    "async functions are not supported",
                )
            )
            continue
        prepared, rejected = _prepare_function(node)
        if rejected is not None:
            unsupported.append(
                UnsupportedFunction(
                    module_path, rejected.function_name, rejected.line, rejected.reason
                )
            )
            continue
        assert prepared is not None
        for problem in prepared.unsupported:
            unsupported.append(
                UnsupportedFunction(module_path, node.name, node.lineno, problem)
            )
        body_cases: list[str] = []
        for index, (values, outcome) in enumerate(prepared.cases):
            if len(candidates) + len(body_cases) >= MAX_GENERATED_PER_MODULE:
                break
            base_name = (
                re.sub(r"[^a-zA-Z0-9_]", "_", prepared.name).strip("_") or "func"
            )
            label = prepared.kind.value.replace("-", "_")
            test_name = f"test_{base_name}_{label}_{index}"
            suffix = 1
            while test_name in used_names:
                suffix += 1
                test_name = f"test_{base_name}_{label}_{index}_{suffix}"
            try:
                code, _ = _candidate_code(test_name, prepared.name, values, outcome)
            except (_Unsupported, _InputError):
                continue
            used_names.add(test_name)
            body_cases.append(code)
            candidates.append(
                TestCandidate(
                    module_path=module_path,
                    function_name=prepared.name,
                    qualified_name=prepared.qualified,
                    test_name=test_name,
                    kind=prepared.kind,
                    line=prepared.line,
                    code=code,
                    reason=prepared.reason,
                    requires_review=True,
                )
            )
        if not body_cases:
            unsupported.append(
                UnsupportedFunction(
                    module_path, node.name, node.lineno, "no renderable test cases"
                )
            )
    load_name = (
        "catch_forge_target_" + re.sub(r"[^a-zA-Z0-9_]", "_", module_path[:-3]).lower()
    )
    header = _header(destination, module_path, load_name)
    notes = [
        "",
        "",
        "# Candidate review status:",
        "# - contract: expected values come from explicit docstring examples.",
        "# - type-derived/characterization: expected values are inferred from the",
        "#   current implementation and are NOT an independent specification.",
    ]
    body = "\n\n".join(candidate.code for candidate in candidates)
    source_code = (
        header
        + "".join(line + "\n" for line in notes)
        + ("\n\n" + body + "\n" if body else "")
    )
    try:
        ast.parse(source_code)
        syntax_valid = True
    except SyntaxError as exc:
        syntax_valid = False
        raise ForgeError("Generated test module failed syntax validation") from exc
    return GeneratedModule(
        module_path=module_path,
        destination=destination,
        candidates=tuple(candidates),
        unsupported=tuple(unsupported),
        source_code=source_code,
        syntax_valid=syntax_valid,
        source_sha256=source_hash,
    )


def generate_module(
    root: Path | str,
    module_path: str,
    *,
    destination: str | None = None,
    max_source_bytes: int = MAX_SOURCE_BYTES,
) -> GeneratedModule:
    """Generate candidate tests for one repository module without executing it."""
    resolved = validate_root(root)
    relative = _safe_module_path(module_path)
    dest = (
        _safe_module_path(destination)
        if destination is not None
        else default_destination(relative)
    )
    if not dest.startswith("tests/"):
        raise ForgeError("Generated tests must be written under tests/")
    source_text = _read_source(resolved, relative, max_source_bytes)
    try:
        tree = ast.parse(source_text, filename=relative)
    except (SyntaxError, ValueError, RecursionError) as exc:
        raise ForgeError("Target module cannot be parsed as Python") from exc
    return _generate_one(resolved, relative, dest, source_text, tree)


def source_modules(root: Path | str) -> tuple[str, ...]:
    """Discover source (non-test) Python modules deterministically."""
    from catch.lens import SourceKind, analyze_repository

    resolved = validate_root(root)
    analysis = analyze_repository(resolved)
    return tuple(
        sorted(item.path for item in analysis.files if item.kind is SourceKind.SOURCE)
    )
