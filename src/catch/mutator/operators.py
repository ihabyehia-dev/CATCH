"""Conservative AST mutation operators with stable identifiers.

Only executable function/method bodies are mutated.  Type annotations,
decorators, defaults, module-level statements and test files are left alone.
Every applied mutation is parsed and compiled (without execution) before it is
accepted; syntactically invalid or identical results are reported as invalid.
"""

from __future__ import annotations

import ast
import copy
import hashlib
import math
from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class MutationOperator(StrEnum):
    ARITHMETIC = "arithmetic"
    COMPARISON = "comparison"
    BOOLEAN = "boolean"
    CONDITIONAL_NEGATION = "conditional-negation"
    CONSTANT = "constant"
    RETURN_VALUE = "return-value"


_ARITHMETIC_MAP: dict[type[ast.operator], tuple[type[ast.operator], ...]] = {
    ast.Add: (ast.Sub, ast.Mult),
    ast.Sub: (ast.Add, ast.Mult),
    ast.Mult: (ast.Add, ast.Sub),
    ast.Div: (ast.Mult, ast.FloorDiv),
    ast.FloorDiv: (ast.Div, ast.Mult),
    ast.Mod: (ast.FloorDiv, ast.Mult),
    ast.Pow: (ast.Mult,),
}

_COMPARISON_MAP: dict[type[ast.cmpop], type[ast.cmpop]] = {
    ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq,
    ast.Lt: ast.LtE,
    ast.LtE: ast.Lt,
    ast.Gt: ast.GtE,
    ast.GtE: ast.Gt,
    ast.In: ast.NotIn,
    ast.NotIn: ast.In,
    ast.Is: ast.IsNot,
    ast.IsNot: ast.Is,
}


@dataclass(frozen=True, slots=True)
class MutantSpec:
    id: str
    file: str
    line: int
    column: int
    operator: MutationOperator
    original: str
    replacement: str
    description: str
    order: int
    kind: str
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "file": self.file,
            "line": self.line,
            "column": self.column,
            "operator": self.operator.value,
            "original": self.original,
            "replacement": self.replacement,
            "description": self.description,
        }


def _op_name(node: ast.AST) -> str:
    return type(node).__name__


def _constant_mutation(value: Any) -> tuple[Any, str, str] | None:
    if isinstance(value, bool):
        return (
            (not value),
            ("True" if value else "False"),
            ("False" if value else "True"),
        )
    if isinstance(value, int):
        if value == 0:
            return 1, "0", "1"
        if value == 1:
            return 0, "1", "0"
        return value + 1, repr(value), repr(value + 1)
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return value + 1.0, repr(value), repr(value + 1.0)
    if isinstance(value, str):
        new_text = "x" if value == "" else ""
        return new_text, repr(value)[:80], repr(new_text)
    return None


def _new_operator(template: type[ast.AST]) -> ast.AST:
    return template()


class _Collector:
    def __init__(self, file: str, max_sites: int) -> None:
        self.file = file
        self.max_sites = max_sites
        self.counter = 0
        self.sites: list[MutantSpec] = []
        self.truncated = False
        self.unsupported = 0

    def _add(
        self,
        node: ast.AST,
        *,
        order: int,
        operator: MutationOperator,
        kind: str,
        detail: str,
        original: str,
        replacement: str,
        description: str,
        line: int | None = None,
        column: int | None = None,
    ) -> None:
        if len(self.sites) >= self.max_sites:
            self.truncated = True
            return
        lineno = getattr(node, "lineno", 1) if line is None else line
        col = getattr(node, "col_offset", 0) if column is None else column
        seed = (
            f"{self.file}\0{operator.value}\0{kind}\0{lineno}\0{col}\0{order}\0{detail}"
        )
        identifier = "m-" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12]
        self.sites.append(
            MutantSpec(
                id=identifier,
                file=self.file,
                line=lineno,
                column=col,
                operator=operator,
                original=original,
                replacement=replacement,
                description=description,
                order=order,
                kind=kind,
                detail=detail,
            )
        )

    def visit(self, node: ast.AST, *, executable: bool) -> None:
        order = self.counter
        self.counter += 1
        if executable:
            if len(self.sites) < self.max_sites:
                self._record(node, order)
            elif self._has_mutation_candidate(node):
                self.truncated = True
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            # Field order matches ast.iter_child_nodes: args, body, decorators,
            # returns, type_comment, type_params.
            self.visit(node.args, executable=False)
            for index, statement in enumerate(node.body):
                is_docstring = (
                    index == 0
                    and isinstance(statement, ast.Expr)
                    and isinstance(statement.value, ast.Constant)
                    and isinstance(statement.value.value, str)
                )
                self.visit(statement, executable=not is_docstring)
            for decorator in node.decorator_list:
                self.visit(decorator, executable=False)
            if node.returns is not None:
                self.visit(node.returns, executable=False)
            for type_param in getattr(node, "type_params", []):
                self.visit(type_param, executable=False)
            return
        if isinstance(node, ast.ClassDef):
            for child in node.bases:
                self.visit(child, executable=False)
            for keyword in node.keywords:
                self.visit(keyword, executable=False)
            for statement in node.body:
                self.visit(statement, executable=False)
            for decorator in node.decorator_list:
                self.visit(decorator, executable=False)
            for type_param in getattr(node, "type_params", []):
                self.visit(type_param, executable=False)
            return
        if isinstance(node, ast.Lambda) and executable:
            self.unsupported += 1
            # Lambda bodies are intentionally not mutated, but traversal order
            # must stay identical to the NodeTransformer so mutation-site
            # numbering remains aligned.
            self.visit(node.args, executable=False)
            self.visit(node.body, executable=False)
            return
        for child_node in ast.iter_child_nodes(node):
            self.visit(child_node, executable=executable)

    @staticmethod
    def _has_mutation_candidate(node: ast.AST) -> bool:
        if isinstance(node, ast.BinOp):
            return bool(_ARITHMETIC_MAP.get(type(node.op)))
        if isinstance(node, ast.Compare):
            return any(type(op) in _COMPARISON_MAP for op in node.ops)
        if isinstance(node, (ast.BoolOp, ast.If)):
            return True
        if isinstance(node, ast.Return):
            return node.value is not None and not (
                isinstance(node.value, ast.Constant) and node.value.value is None
            )
        if isinstance(node, ast.Constant):
            return _constant_mutation(node.value) is not None
        return False

    def _record(self, node: ast.AST, order: int) -> None:
        if isinstance(node, ast.BinOp):
            alternatives = _ARITHMETIC_MAP.get(type(node.op))
            if alternatives:
                for arithmetic_type in alternatives:
                    self._add(
                        node,
                        order=order,
                        operator=MutationOperator.ARITHMETIC,
                        kind=(
                            f"binom:{type(node.op).__name__}->"
                            f"{arithmetic_type.__name__}"
                        ),
                        detail=(
                            f"{type(node.op).__name__}->{arithmetic_type.__name__}"
                        ),
                        original=_op_name(node.op),
                        replacement=arithmetic_type.__name__,
                        description=(
                            f"replace arithmetic operator {_op_name(node.op)} "
                            f"with {arithmetic_type.__name__}"
                        ),
                    )
            return
        if isinstance(node, ast.Compare):
            for index, comparison_op in enumerate(node.ops):
                comparison_type = _COMPARISON_MAP.get(type(comparison_op))
                if comparison_type is not None:
                    self._add(
                        node,
                        order=order,
                        operator=MutationOperator.COMPARISON,
                        kind=(
                            f"compare:{index}:{type(comparison_op).__name__}->"
                            f"{comparison_type.__name__}"
                        ),
                        detail=(
                            f"{index}:{type(comparison_op).__name__}->"
                            f"{comparison_type.__name__}"
                        ),
                        original=_op_name(comparison_op),
                        replacement=comparison_type.__name__,
                        description=(
                            f"replace comparison operator {_op_name(comparison_op)} "
                            f"with {comparison_type.__name__}"
                        ),
                    )
            return
        if isinstance(node, ast.BoolOp):
            replacement_bool: type[ast.boolop] = (
                ast.Or if isinstance(node.op, ast.And) else ast.And
            )
            self._add(
                node,
                order=order,
                operator=MutationOperator.BOOLEAN,
                kind=f"bool:{type(node.op).__name__}->{replacement_bool.__name__}",
                detail=f"{type(node.op).__name__}->{replacement_bool.__name__}",
                original=_op_name(node.op),
                replacement=replacement_bool.__name__,
                description=(
                    f"replace boolean operator {_op_name(node.op)} "
                    f"with {replacement_bool.__name__}"
                ),
            )
            return
        if isinstance(node, ast.If):
            if isinstance(node.test, ast.UnaryOp) and isinstance(node.test.op, ast.Not):
                self._add(
                    node,
                    order=order,
                    operator=MutationOperator.CONDITIONAL_NEGATION,
                    kind="if:remove-not",
                    detail="remove-not",
                    original="not <condition>",
                    replacement="<condition>",
                    description="remove negation from if condition",
                )
            else:
                self._add(
                    node,
                    order=order,
                    operator=MutationOperator.CONDITIONAL_NEGATION,
                    kind="if:negate",
                    detail="negate",
                    original="<condition>",
                    replacement="not <condition>",
                    description="negate if condition",
                )
            return
        if isinstance(node, ast.Return):
            if node.value is not None and not (
                isinstance(node.value, ast.Constant) and node.value.value is None
            ):
                self._add(
                    node,
                    order=order,
                    operator=MutationOperator.RETURN_VALUE,
                    kind="return:none",
                    detail="none",
                    original="return <value>",
                    replacement="return None",
                    description="replace return value with None",
                )
            return
        if isinstance(node, ast.Constant):
            mutated = _constant_mutation(node.value)
            if mutated is not None:
                _new_value, constant_original, constant_replacement = mutated
                text = repr(node.value)
                self._add(
                    node,
                    order=order,
                    operator=MutationOperator.CONSTANT,
                    kind=f"constant:{type(node.value).__name__}",
                    detail=f"{type(node.value).__name__}:{text[:40]}",
                    original=constant_original,
                    replacement=constant_replacement,
                    description=(
                        f"replace constant {text[:60]} with {constant_replacement[:60]}"
                    ),
                )


class _ApplyTransformer(ast.NodeTransformer):
    def __init__(self, target_order: int, spec: MutantSpec) -> None:
        self.target_order = target_order
        self.spec = spec
        self.counter = 0
        self.applied = False

    def visit(self, node: ast.AST) -> ast.AST:
        order = self.counter
        self.counter += 1
        if order == self.target_order:
            mutated = self._mutate(node)
            if mutated is not None:
                self.applied = True
                return mutated
        result: ast.AST = super().visit(node)
        return result

    def _mutate(self, node: ast.AST) -> ast.AST | None:
        kind = self.spec.kind
        detail = self.spec.detail
        if isinstance(node, ast.BinOp) and kind.startswith("binom:"):
            replacement = detail.split("->", 1)[1]
            operator_type = getattr(ast, replacement, None)
            if isinstance(operator_type, type) and issubclass(
                operator_type, ast.operator
            ):
                node.op = operator_type()
                return node
            return None
        if isinstance(node, ast.Compare) and kind.startswith("compare:"):
            index_text, rest = detail.split(":", 1)
            replacement = rest.split("->", 1)[1]
            operator_type = getattr(ast, replacement, None)
            if isinstance(operator_type, type) and issubclass(operator_type, ast.cmpop):
                node.ops[int(index_text)] = operator_type()
                return node
            return None
        if isinstance(node, ast.BoolOp) and kind.startswith("bool:"):
            replacement = detail.split("->", 1)[1]
            operator_type = getattr(ast, replacement, None)
            if isinstance(operator_type, type) and issubclass(
                operator_type, ast.boolop
            ):
                node.op = operator_type()
                return node
            return None
        if isinstance(node, ast.If) and kind in ("if:negate", "if:remove-not"):
            if kind == "if:negate":
                node.test = ast.UnaryOp(op=ast.Not(), operand=node.test)
                ast.copy_location(node.test, node)
            elif isinstance(node.test, ast.UnaryOp) and isinstance(
                node.test.op, ast.Not
            ):
                node.test = node.test.operand
            else:
                return None
            return node
        if isinstance(node, ast.Return) and kind == "return:none":
            node.value = ast.Constant(value=None)
            return node
        if isinstance(node, ast.Constant) and kind.startswith("constant:"):
            mutated = _constant_mutation(node.value)
            if mutated is None:
                return None
            node.value = mutated[0]
            return node
        return None


def collect_mutants(
    source: str,
    file: str,
    *,
    max_sites: int = 1000,
) -> tuple[tuple[MutantSpec, ...], bool, int]:
    """Collect deterministic mutation sites without executing or rewriting source."""
    if max_sites < 1:
        raise ValueError("max_sites must be positive")
    try:
        tree = ast.parse(source, filename=file)
    except (SyntaxError, ValueError, RecursionError) as exc:
        raise ValueError("Source cannot be parsed for mutation") from exc
    collector = _Collector(file, max_sites)
    collector.visit(tree, executable=False)
    return tuple(collector.sites), collector.truncated, collector.unsupported


def apply_mutant(
    source: str, spec: MutantSpec, *, original_tree: ast.AST | None = None
) -> str | None:
    """Return mutated source for the exact site, or None if not applicable."""
    try:
        tree = (
            original_tree
            if original_tree is not None
            else ast.parse(source, filename=spec.file)
        )
    except (SyntaxError, ValueError, RecursionError):
        return None
    copied = copy.deepcopy(tree)
    transformer = _ApplyTransformer(spec.order, spec)
    transformed = transformer.visit(copied)
    if not transformer.applied:
        return None
    try:
        ast.fix_missing_locations(transformed)
        mutated = ast.unparse(transformed)
    except (ValueError, TypeError, RecursionError):
        return None
    return mutated
