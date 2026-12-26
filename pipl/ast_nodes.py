"""AST node definitions for the .sat domain-specific language."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass(frozen=True)
class Span:
    line: int
    col: int


# ---------------------------------------------------------------------------
# Statements & Program
# ---------------------------------------------------------------------------

@dataclass
class Program:
    name: Optional[str] = None
    params: list[ParamDecl] = field(default_factory=list)
    lets: list[LetDecl] = field(default_factory=list)
    shows: list[str] = field(default_factory=list)
    formulas: list[Formula] = field(default_factory=list)


@dataclass
class ParamDecl:
    name: str
    default: Optional[Expr]
    span: Span


@dataclass
class LetDecl:
    name: str
    value: Expr
    span: Span


# ---------------------------------------------------------------------------
# Value / Index / Set Expressions
# ---------------------------------------------------------------------------

class Expr:
    span: Span


@dataclass
class IntLit(Expr):
    value: int
    span: Span


@dataclass
class StrLit(Expr):
    value: str
    span: Span


@dataclass
class BoolLit(Expr):
    value: bool
    span: Span


@dataclass
class Ident(Expr):
    name: str
    span: Span


@dataclass
class UnaryOp(Expr):
    op: str  # "-", "not"
    operand: Expr
    span: Span


@dataclass
class BinOp(Expr):
    op: str  # "+", "-", "*", "//", "/", "%", "==", "!=", "<", "<=", ">", ">=", "and", "or", "in", "not in", "union", "intersect", "diff"
    left: Expr
    right: Expr
    span: Span


@dataclass
class RangeExpr(Expr):
    start: Expr
    end: Expr
    span: Span


@dataclass
class CardExpr(Expr):
    target: Expr
    span: Span


@dataclass
class CallExpr(Expr):
    name: str
    args: list[Expr]
    span: Span


@dataclass
class IndexExpr(Expr):
    target: Expr
    indices: list[Expr]
    span: Span


@dataclass
class SetLit(Expr):
    elements: list[Expr]
    span: Span


@dataclass
class TupleLit(Expr):
    elements: list[Expr]
    span: Span


@dataclass
class SetComp(Expr):
    element: Expr
    generators: list[Generator]
    span: Span


# ---------------------------------------------------------------------------
# Generators & Binding Patterns
# ---------------------------------------------------------------------------

class Pattern:
    span: Span


@dataclass
class VarPattern(Pattern):
    name: str
    span: Span


@dataclass
class EdgePattern(Pattern):
    u: str
    v: str
    alias: Optional[str]
    span: Span


@dataclass
class TuplePattern(Pattern):
    names: list[str]
    alias: Optional[str]
    span: Span


@dataclass
class Generator:
    pattern: Pattern
    domain: Expr
    guard: Optional[Expr]
    span: Span


# ---------------------------------------------------------------------------
# Propositional Formulas
# ---------------------------------------------------------------------------

class Formula:
    span: Span


@dataclass
class FormulaBool(Formula):
    value: bool
    span: Span


@dataclass
class PropVar(Formula):
    family: Optional[str]  # e.g. "pos" for pos[v, i], or None for [v, i]
    indices: list[Expr]
    span: Span


@dataclass
class FormulaNot(Formula):
    operand: Formula
    span: Span


@dataclass
class FormulaBinOp(Formula):
    op: str  # "and", "or", "xor", "=>", "<=>"
    left: Formula
    right: Formula
    span: Span


@dataclass
class QuantFormula(Formula):
    kind: str  # "AND" or "OR"
    generators: list[Generator]
    body: Formula
    span: Span


@dataclass
class AggregateFormula(Formula):
    kind: str  # "at_most_one", "at_least_one", "exactly_one", "none", "all"
    items: list[Formula]
    generators: list[Generator]
    span: Span
