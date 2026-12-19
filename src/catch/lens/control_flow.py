"""Deterministic, non-executing Python control-flow facts.

Cyclomatic complexity: 1 + if/for/async-for/while/except-handler/
conditional-expression decisions + additional match cases after the first
unguarded case + each Boolean and/or operand after the first. Guards add one.
Comprehension generators and their filters add decisions. Nested functions,
classes and lambdas have independent scopes; their decisions are not charged
to the enclosing function. This is a syntactic metric, not runtime coverage.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class FlowFact:
    kind: str
    line: int
    column: int
    end_line: int
    owner: str | None
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "line": self.line,
            "column": self.column,
            "end_line": self.end_line,
            "owner": self.owner,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class ComplexityFact:
    qualified_name: str
    line: int
    end_line: int
    is_async: bool
    complexity: int
    threshold: int

    @property
    def exceeds_threshold(self) -> bool:
        return self.complexity > self.threshold

    def to_dict(self) -> dict[str, Any]:
        return {
            "qualified_name": self.qualified_name,
            "line": self.line,
            "end_line": self.end_line,
            "is_async": self.is_async,
            "complexity": self.complexity,
            "threshold": self.threshold,
            "exceeds_threshold": self.exceeds_threshold,
        }


@dataclass(frozen=True)
class ControlFlowAnalysis:
    facts: tuple[FlowFact, ...]
    functions: tuple[ComplexityFact, ...]
    module_complexity: int
    threshold: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "facts": [fact.to_dict() for fact in self.facts],
            "functions": [item.to_dict() for item in self.functions],
            "module_complexity": self.module_complexity,
            "threshold": self.threshold,
        }


def analyze_control_flow(source: str, *, threshold: int = 10) -> ControlFlowAnalysis:
    """Analyze Python source without importing or executing it.

    Raises SyntaxError for malformed source and ValueError for invalid thresholds.
    """
    if threshold < 1:
        raise ValueError("threshold must be positive")
    tree = ast.parse(source)
    facts: list[FlowFact] = []
    functions: list[ComplexityFact] = []
    scores: dict[str | None, int] = {None: 1}
    elif_nodes: set[int] = set()
    # Iterative DFS: explicit scope ownership prevents nested scope leakage.
    stack: list[tuple[ast.AST, str | None, str]] = [(tree, None, "")]
    while stack:
        node, owner, prefix = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            name = prefix + node.name
            scores[name] = 1
            functions.append(
                ComplexityFact(
                    name,
                    node.lineno,
                    node.end_lineno or node.lineno,
                    isinstance(node, ast.AsyncFunctionDef),
                    0,
                    threshold,
                )
            )
            # Decorators and annotations execute/evaluate in the outer scope.
            outer = [*node.decorator_list, *node.args.defaults]
            outer.extend(default for default in node.args.kw_defaults if default)
            if node.returns is not None:
                outer.append(node.returns)
            stack.extend((child, owner, prefix) for child in reversed(outer))
            stack.extend((child, name, name + ".") for child in reversed(node.body))
            continue
        if isinstance(node, ast.ClassDef):
            name = prefix + node.name
            stack.extend(
                (child, owner, prefix) for child in reversed(node.decorator_list)
            )
            stack.extend((child, owner, prefix) for child in reversed(node.bases))
            stack.extend((child, name, name + ".") for child in reversed(node.body))
            continue
        if isinstance(node, ast.Lambda):
            # Lambda is a separate callable scope; no enclosing score leakage.
            continue
        kind = ""
        detail = ""
        increment = 0
        if isinstance(node, ast.If):
            kind, increment = "if", 1
            if id(node) in elif_nodes:
                kind = "elif"
            if len(node.orelse) == 1 and isinstance(node.orelse[0], ast.If):
                elif_nodes.add(id(node.orelse[0]))
            if node.orelse and not (
                len(node.orelse) == 1 and isinstance(node.orelse[0], ast.If)
            ):
                facts.append(
                    FlowFact(
                        "else",
                        node.orelse[0].lineno,
                        node.orelse[0].col_offset,
                        node.orelse[-1].end_lineno or node.orelse[-1].lineno,
                        owner,
                    )
                )
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
            kind, increment = type(node).__name__.lower(), 1
            if node.orelse:
                facts.append(
                    FlowFact(
                        "loop-else",
                        node.orelse[0].lineno,
                        node.orelse[0].col_offset,
                        node.orelse[-1].end_lineno or node.orelse[-1].lineno,
                        owner,
                    )
                )
        elif isinstance(node, ast.Match):
            kind = "match"
            # First case is baseline; additional cases contribute decisions.
            increment = max(0, len(node.cases) - 1)
        elif isinstance(node, ast.match_case):
            kind = "case"
            if node.guard is not None:
                increment = 1
                detail = "guarded"
        elif isinstance(node, ast.ExceptHandler):
            kind, increment = "except", 1
            detail = (
                "bare"
                if node.type is None
                else "broad"
                if isinstance(node.type, ast.Name)
                and node.type.id in {"Exception", "BaseException"}
                else "typed"
            )
        elif isinstance(node, (ast.Try, ast.TryStar)):
            kind = "try"
            for section, children in (
                ("try-else", node.orelse),
                ("finally", node.finalbody),
            ):
                if children:
                    facts.append(
                        FlowFact(
                            section,
                            children[0].lineno,
                            children[0].col_offset,
                            children[-1].end_lineno or children[-1].lineno,
                            owner,
                        )
                    )
        elif isinstance(node, ast.Raise):
            kind = "raise"
            detail = "reraise" if node.exc is None else "explicit"
        elif isinstance(node, ast.BoolOp):
            kind, increment = "boolean", len(node.values) - 1
            detail = type(node.op).__name__.lower()
        elif isinstance(node, ast.IfExp):
            kind, increment = "conditional-expression", 1
        elif isinstance(node, ast.comprehension):
            increment = 1 + len(node.ifs)
            # Comprehensions lack a guaranteed source position on this node.
        if increment:
            scores[owner] = scores.get(owner, 1) + increment
        location = node.pattern if isinstance(node, ast.match_case) else node
        if kind and hasattr(location, "lineno"):
            facts.append(
                FlowFact(
                    kind,
                    location.lineno,
                    getattr(location, "col_offset", 0),
                    getattr(location, "end_lineno", None) or location.lineno,
                    owner,
                    detail,
                )
            )
        stack.extend(
            (child, owner, prefix)
            for child in reversed(list(ast.iter_child_nodes(node)))
        )
    facts.sort(key=lambda f: (f.line, f.column, f.kind, f.owner or ""))
    scored = tuple(
        ComplexityFact(
            item.qualified_name,
            item.line,
            item.end_line,
            item.is_async,
            scores[item.qualified_name],
            threshold,
        )
        for item in sorted(functions, key=lambda f: (f.line, f.qualified_name))
    )
    return ControlFlowAnalysis(tuple(facts), scored, scores[None], threshold)
