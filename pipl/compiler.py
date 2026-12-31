"""Grounder and CNF compiler implementing Chapters 2, 3, and 8 of IAI-TR-93-3."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterator, Optional

from .ast_nodes import (
    AggregateFormula,
    BinOp,
    BoolLit,
    CallExpr,
    CardExpr,
    EdgePattern,
    Expr,
    Formula,
    FormulaBinOp,
    FormulaBool,
    FormulaNot,
    Generator,
    Ident,
    IndexExpr,
    IntLit,
    Pattern,
    Program,
    PropVar,
    QuantFormula,
    RangeExpr,
    SetComp,
    SetLit,
    Span,
    StrLit,
    TupleLit,
    TuplePattern,
    UnaryOp,
    VarPattern,
)
from .inputs import Arc, Edge, Graph, InstanceData


class CompileError(RuntimeError):
    def __init__(self, message: str, span: Optional[Span] = None):
        if span is not None:
            super().__init__(f"Compile error at line {span.line}, col {span.col}: {message}")
        else:
            super().__init__(f"Compile error: {message}")
        self.span = span


# ---------------------------------------------------------------------------
# Compiled CNF Instance
# ---------------------------------------------------------------------------

@dataclass
class CNFInstance:
    problem_name: Optional[str]
    var_to_id: dict[str, int]
    id_to_var: list[str]            # 1-indexed (id_to_var[0] == "")
    user_var_ids: list[int]         # All non-auxiliary variable IDs in creation order
    show_var_ids: list[int]         # Projected/displayed variable IDs
    clauses: list[list[int]]
    unsat: bool = False
    num_aux_vars: int = 0
    amo_encoding: str = "auto"

    @property
    def num_vars(self) -> int:
        return len(self.id_to_var) - 1

    @property
    def num_clauses(self) -> int:
        return len(self.clauses)

    def export_dimacs(self) -> str:
        lines: list[str] = []
        if self.problem_name:
            lines.append(f"c Problem: {self.problem_name}")
        lines.append(f"c User variables: {len(self.user_var_ids)}, Internal variables: {self.num_aux_vars}")
        for vid in self.user_var_ids:
            lines.append(f"c var {vid} {self.id_to_var[vid]}")
        nvars = max(self.num_vars, 1) if self.clauses else self.num_vars
        lines.append(f"p cnf {nvars} {len(self.clauses)}")
        for cl in self.clauses:
            lines.append(" ".join(str(lit) for lit in cl) + " 0")
        return "\n".join(lines) + "\n"

    def export_lp(self) -> str:
        """Export CNF as a 0-1 Integer Linear Program in CPLEX LP format (for glpsol / cplex)."""
        obj_expr = "0 x1" if self.num_vars > 0 else "0"
        lines: list[str] = ["Minimize", f" obj: {obj_expr}", "Subject To"]
        for idx, cl in enumerate(self.clauses, 1):
            terms: list[str] = []
            neg_count = 0
            for lit in cl:
                if lit > 0:
                    terms.append(f"+ x{lit}")
                else:
                    terms.append(f"- x{-lit}")
                    neg_count += 1
            rhs = 1 - neg_count
            if terms:
                lhs = " ".join(terms)
                if lhs.startswith("+ "):
                    lhs = lhs[2:]
                lines.append(f" c{idx}: {lhs} >= {rhs}")
            else:
                # Empty clause -> infeasible constraint 0 >= 1
                lines.append(f" c{idx}: 0 >= 1")
        if self.num_vars > 0:
            lines.append("Binary")
            # Wrap lines to keep LP solvers happy
            chunk: list[str] = []
            for vid in range(1, self.num_vars + 1):
                chunk.append(f"x{vid}")
                if len(chunk) >= 16:
                    lines.append(" " + " ".join(chunk))
                    chunk = []
            if chunk:
                lines.append(" " + " ".join(chunk))
        lines.append("End")
        return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Grounded Boolean IR (before CNF lowering)
# ---------------------------------------------------------------------------

class IR:
    pass


@dataclass(frozen=True)
class IRConst(IR):
    value: bool


@dataclass(frozen=True)
class IRLit(IR):
    lit: int  # positive or negative DIMACS var id


@dataclass(frozen=True)
class IRAnd(IR):
    args: tuple[IR, ...]


@dataclass(frozen=True)
class IROr(IR):
    args: tuple[IR, ...]


@dataclass(frozen=True)
class IRAtMostOne(IR):
    lits: tuple[int, ...]


def _make_and(items: list[IR]) -> IR:
    flat: list[IR] = []
    seen: set[IR] = set()
    for it in items:
        if isinstance(it, IRConst):
            if not it.value:
                return IRConst(False)
            continue
        if isinstance(it, IRAnd):
            for sub in it.args:
                if sub not in seen:
                    seen.add(sub)
                    flat.append(sub)
        else:
            if isinstance(it, IRLit) and IRLit(-it.lit) in seen:
                return IRConst(False)
            if it not in seen:
                seen.add(it)
                flat.append(it)
    if not flat:
        return IRConst(True)
    if len(flat) == 1:
        return flat[0]
    return IRAnd(tuple(flat))


def _make_or(items: list[IR]) -> IR:
    flat: list[IR] = []
    seen: set[IR] = set()
    for it in items:
        if isinstance(it, IRConst):
            if it.value:
                return IRConst(True)
            continue
        if isinstance(it, IROr):
            for sub in it.args:
                if sub not in seen:
                    seen.add(sub)
                    flat.append(sub)
        else:
            if isinstance(it, IRLit) and IRLit(-it.lit) in seen:
                return IRConst(True)
            if it not in seen:
                seen.add(it)
                flat.append(it)
    if not flat:
        return IRConst(False)
    if len(flat) == 1:
        return flat[0]
    return IROr(tuple(flat))


def _negate_ir(node: IR) -> IR:
    """Push negation inward to produce Negation Normal Form (NNF)."""
    if isinstance(node, IRConst):
        return IRConst(not node.value)
    if isinstance(node, IRLit):
        return IRLit(-node.lit)
    if isinstance(node, IRAnd):
        return _make_or([_negate_ir(c) for c in node.args])
    if isinstance(node, IROr):
        return _make_and([_negate_ir(c) for c in node.args])
    if isinstance(node, IRAtMostOne):
        # not at_most_one(l_1, ..., l_k)  <=>  OR_{i < j} (l_i and l_j)
        lits = node.lits
        pairs: list[IR] = []
        for i in range(len(lits)):
            for j in range(i + 1, len(lits)):
                pairs.append(_make_and([IRLit(lits[i]), IRLit(lits[j])]))
        return _make_or(pairs)
    raise AssertionError(f"Unhandled IR node: {node!r}")


# ---------------------------------------------------------------------------
# Compiler
# ---------------------------------------------------------------------------

def _bitlen(x: int) -> int:
    """ceil(log2(x + 1)) as used in Chapter 5 of IAI-TR-93-3."""
    if x <= 0:
        return 1
    return int(x).bit_length()


def _ceil_log2(x: int) -> int:
    """Exact ceil(log2(x)) for positive integers."""
    if x <= 1:
        return 0
    return (int(x) - 1).bit_length()


def _bit(x: int, j: int) -> int:
    """j-th binary digit (0-indexed LSB) of integer x."""
    if j < 0:
        return 0
    return (int(x) >> int(j)) & 1


def _binary(x: int) -> list[int]:
    """PARI/GP-compatible binary(x): MSB-first list of binary digits ([] for 0)."""
    n = abs(int(x))
    if n == 0:
        return []
    return [int(ch) for ch in bin(n)[2:]]


def _fmt_val(v: Any) -> str:
    if isinstance(v, (Edge, Arc)):
        return str(v)
    if isinstance(v, tuple):
        return "(" + ",".join(_fmt_val(x) for x in v) + ")"
    return str(v)


class Compiler:
    def __init__(
        self,
        instance: InstanceData,
        cli_params: Optional[dict[str, Any]] = None,
        amo_encoding: str = "auto",
    ):
        if amo_encoding not in ("auto", "pairwise", "sequential"):
            raise ValueError(f"Unknown amo_encoding: {amo_encoding!r}")
        self.instance = instance
        self.cli_params = cli_params or {}
        self.amo_encoding = amo_encoding

        self.var_to_id: dict[str, int] = {}
        self.id_to_var: list[str] = [""]
        self.user_var_ids: list[int] = []
        self.var_families: dict[int, Optional[str]] = {}
        self.clauses: list[list[int]] = []
        self.unsat: bool = False
        self.num_aux_vars: int = 0

        # Tseitin CSE cache: canonical IR -> positive aux literal id
        self._tseitin_cache: dict[IR, int] = {}

        self.env: dict[str, Any] = {}
        self._init_env()

    def _init_env(self) -> None:
        g: Optional[Graph] = self.instance.graph
        if g is not None:
            self.env["V"] = g.vertices
            self.env["E"] = g.edges
            self.env["A"] = g.arcs
            if g.vertices:
                self.env["v0"] = g.vertices[0]
            self.env["triangles"] = g.triangles()

        # Extras from JSON (e.g., A, B, S, C, Sigma, x)
        for k, v in self.instance.extras.items():
            self.env[k] = v

        # Instance params (can be overridden by CLI params)
        for k, v in self.instance.params.items():
            self.env[k] = v
        for k, v in self.cli_params.items():
            self.env[k] = v

    # -----------------------------------------------------------------------
    # Variable management
    # -----------------------------------------------------------------------

    def get_user_var(self, family: Optional[str], indices: list[Any]) -> int:
        if family is None:
            name = "[" + ",".join(_fmt_val(x) for x in indices) + "]"
        elif indices:
            name = f"{family}[" + ",".join(_fmt_val(x) for x in indices) + "]"
        else:
            name = family
        vid = self.var_to_id.get(name)
        if vid is None:
            vid = len(self.id_to_var)
            self.var_to_id[name] = vid
            self.id_to_var.append(name)
            self.user_var_ids.append(vid)
            self.var_families[vid] = family
        return vid

    def new_aux_var(self, prefix: str = "__aux") -> int:
        self.num_aux_vars += 1
        vid = len(self.id_to_var)
        name = f"{prefix}_{self.num_aux_vars}"
        self.var_to_id[name] = vid
        self.id_to_var.append(name)
        return vid

    def add_clause(self, lits: list[int]) -> None:
        """Add a clause after deduplication and tautology elimination."""
        seen: set[int] = set()
        cleaned: list[int] = []
        for lit in lits:
            if -lit in seen:
                return  # Tautology
            if lit not in seen:
                seen.add(lit)
                cleaned.append(lit)
        if not cleaned:
            self.unsat = True
            self.clauses.append([])
        else:
            self.clauses.append(cleaned)

    # -----------------------------------------------------------------------
    # Main compilation entry point
    # -----------------------------------------------------------------------

    def compile(self, program: Program) -> CNFInstance:
        # 1. Resolve params
        for p in program.params:
            if p.name in self.cli_params:
                self.env[p.name] = self.cli_params[p.name]
            elif p.name in self.env:
                pass  # Already provided by instance file
            elif p.default is not None:
                self.env[p.name] = self.eval_expr(p.default, self.env)
            else:
                raise CompileError(
                    f"Missing required parameter '{p.name}' (pass via -P {p.name}=<value> or in instance file)",
                    p.span,
                )

        # 2. Evaluate let declarations
        for decl in program.lets:
            self.env[decl.name] = self.eval_expr(decl.value, self.env)

        # 3. Ground and lower every top-level formula
        for formula in program.formulas:
            ir = self.ground_formula(formula, self.env)
            self.assert_ir(ir)

        # 4. Determine projected / displayed variables
        if program.shows:
            show_set = set(program.shows)
            show_ids = [
                vid for vid in self.user_var_ids if self.var_families.get(vid) in show_set
            ]
        else:
            show_ids = list(self.user_var_ids)

        return CNFInstance(
            problem_name=program.name,
            var_to_id=self.var_to_id,
            id_to_var=self.id_to_var,
            user_var_ids=self.user_var_ids,
            show_var_ids=show_ids,
            clauses=self.clauses,
            unsat=self.unsat,
            num_aux_vars=self.num_aux_vars,
            amo_encoding=self.amo_encoding,
        )

    # -----------------------------------------------------------------------
    # Expression evaluation (for indices, domains, guards, lets)
    # -----------------------------------------------------------------------

    def eval_expr(self, expr: Expr, env: dict[str, Any]) -> Any:
        if isinstance(expr, IntLit):
            return expr.value
        if isinstance(expr, StrLit):
            return expr.value
        if isinstance(expr, BoolLit):
            return expr.value
        if isinstance(expr, Ident):
            if expr.name not in env:
                raise CompileError(f"Undefined identifier '{expr.name}'", expr.span)
            return env[expr.name]

        if isinstance(expr, UnaryOp):
            val = self.eval_expr(expr.operand, env)
            if expr.op == "-":
                return -val
            if expr.op == "not":
                return not bool(val)
            raise CompileError(f"Unknown unary operator {expr.op!r}", expr.span)

        if isinstance(expr, RangeExpr):
            a = int(self.eval_expr(expr.start, env))
            b = int(self.eval_expr(expr.end, env))
            return list(range(a, b + 1))

        if isinstance(expr, CardExpr):
            target = self.eval_expr(expr.target, env)
            return len(target)

        if isinstance(expr, SetLit):
            elems = [self.eval_expr(e, env) for e in expr.elements]
            return elems

        if isinstance(expr, TupleLit):
            return tuple(self.eval_expr(e, env) for e in expr.elements)

        if isinstance(expr, SetComp):
            out: list[Any] = []
            for sub_env in self.iter_generators(expr.generators, env):
                out.append(self.eval_expr(expr.element, sub_env))
            return out

        if isinstance(expr, IndexExpr):
            target = self.eval_expr(expr.target, env)
            idxs = [self.eval_expr(i, env) for i in expr.indices]
            cur = target
            for idx in idxs:
                if isinstance(cur, (list, tuple, str)):
                    # 1-based indexing to match IAI-TR-93-3 math notation!
                    i = int(idx)
                    if i < 1 or i > len(cur):
                        raise CompileError(
                            f"Index {i} out of bounds for sequence of length {len(cur)} (1-based)",
                            expr.span,
                        )
                    cur = cur[i - 1]
                elif isinstance(cur, dict):
                    cur = cur[idx]
                else:
                    raise CompileError(f"Cannot index into {type(cur).__name__}", expr.span)
            return cur

        if isinstance(expr, CallExpr):
            return self._eval_call(expr, env)

        if isinstance(expr, BinOp):
            op = expr.op
            # Short-circuit boolean operators
            if op == "and":
                return bool(self.eval_expr(expr.left, env)) and bool(self.eval_expr(expr.right, env))
            if op == "or":
                return bool(self.eval_expr(expr.left, env)) or bool(self.eval_expr(expr.right, env))

            left = self.eval_expr(expr.left, env)
            right = self.eval_expr(expr.right, env)

            if op == "+":
                return left + right
            if op == "-":
                return left - right
            if op == "*":
                return left * right
            if op in ("//", "/"):
                return left // right
            if op == "%":
                return left % right
            if op == "==":
                return left == right
            if op == "!=":
                return left != right
            if op == "<":
                return left < right
            if op == "<=":
                return left <= right
            if op == ">":
                return left > right
            if op == ">=":
                return left >= right
            if op == "in":
                return self._check_in(left, right)
            if op == "not in":
                return not self._check_in(left, right)
            if op == "union":
                seen: list[Any] = list(left)
                for item in right:
                    if item not in seen:
                        seen.append(item)
                return seen
            if op == "intersect":
                rset = set(right)
                return [item for item in left if item in rset]
            if op == "diff":
                rset = set(right)
                return [item for item in left if item not in rset]

            raise CompileError(f"Unknown binary operator {op!r}", expr.span)

        raise CompileError(f"Unsupported expression node: {expr!r}")

    def _check_in(self, item: Any, container: Any) -> bool:
        # Handle `{u, v} in E` where SetLit([u, v]) is compared against list[Edge]
        if isinstance(item, list) and len(item) == 2 and container and isinstance(container[0], Edge):
            return Edge(item[0], item[1]) in container
        if isinstance(item, tuple) and len(item) == 2 and container and isinstance(container[0], Arc):
            return Arc(item[0], item[1]) in container
        return item in container

    def _eval_call(self, expr: CallExpr, env: dict[str, Any]) -> Any:
        name = expr.name
        args = [self.eval_expr(a, env) for a in expr.args]
        g = self.instance.graph

        if name == "min":
            return min(args) if len(args) > 1 else min(args[0])
        if name == "max":
            return max(args) if len(args) > 1 else max(args[0])
        if name == "abs":
            return abs(args[0])
        if name == "bitlen":
            # bitlen(K) = ceil(log2(K + 1))
            return _bitlen(args[0])
        if name == "ceil_log2":
            return _ceil_log2(args[0])
        if name == "bit":
            return _bit(args[0], args[1])
        if name == "binary":
            return _binary(args[0])
        if name == "len":
            return len(args[0])
        if name == "N":
            if g is None:
                raise CompileError("N(v) requires a graph input", expr.span)
            return g.neighbors(int(args[0]))
        if name == "N_in":
            if g is None:
                raise CompileError("N_in(v) requires a graph input", expr.span)
            return g.in_neighbors(int(args[0]))
        if name == "N_out":
            if g is None:
                raise CompileError("N_out(v) requires a graph input", expr.span)
            return g.out_neighbors(int(args[0]))
        if name == "inc":
            if g is None:
                raise CompileError("inc(v) requires a graph input", expr.span)
            return g.incident_edges(int(args[0]))
        if name == "adj_edges":
            if g is None:
                raise CompileError("adj_edges(e) requires a graph input", expr.span)
            e = args[0] if isinstance(args[0], Edge) else Edge(args[0][0], args[0][1])
            return g.adjacent_edges(e)
        if name == "cycles":
            if g is None:
                raise CompileError("cycles(L) requires a graph input", expr.span)
            return g.simple_cycles(int(args[0]))
        if name == "edge":
            return Edge(int(args[0]), int(args[1]))
        if name == "arc":
            return Arc(int(args[0]), int(args[1]))

        raise CompileError(f"Unknown built-in function '{name}'", expr.span)

    # -----------------------------------------------------------------------
    # Generator iteration
    # -----------------------------------------------------------------------

    def iter_generators(
        self, gens: list[Generator], env: dict[str, Any]
    ) -> Iterator[dict[str, Any]]:
        if not gens:
            yield env
            return

        gen = gens[0]
        rest = gens[1:]
        domain = self.eval_expr(gen.domain, env)
        if not hasattr(domain, "__iter__"):
            raise CompileError(
                f"Generator domain is not iterable: {domain!r}", gen.span
            )

        for item in domain:
            sub_env = dict(env)
            self._bind_pattern(gen.pattern, item, sub_env)
            if gen.guard is not None:
                if not bool(self.eval_expr(gen.guard, sub_env)):
                    continue
            yield from self.iter_generators(rest, sub_env)

    def _bind_pattern(self, pat: Pattern, item: Any, env: dict[str, Any]) -> None:
        if isinstance(pat, VarPattern):
            env[pat.name] = item
            return
        if isinstance(pat, EdgePattern):
            if isinstance(item, Edge):
                env[pat.u] = item.u
                env[pat.v] = item.v
            elif isinstance(item, (tuple, list)) and len(item) == 2:
                env[pat.u] = item[0]
                env[pat.v] = item[1]
            else:
                raise CompileError(
                    f"Cannot unpack {item!r} as edge {{{pat.u}, {pat.v}}}", pat.span
                )
            if pat.alias is not None:
                env[pat.alias] = item
            return
        if isinstance(pat, TuplePattern):
            if isinstance(item, (Arc, Edge)):
                vals = (item.u, item.v)
            elif isinstance(item, (tuple, list)):
                vals = tuple(item)
            else:
                raise CompileError(
                    f"Cannot unpack {item!r} as tuple ({', '.join(pat.names)})", pat.span
                )
            if len(vals) != len(pat.names):
                raise CompileError(
                    f"Tuple arity mismatch: expected {len(pat.names)}, got {len(vals)}",
                    pat.span,
                )
            for name, val in zip(pat.names, vals):
                env[name] = val
            if pat.alias is not None:
                env[pat.alias] = item
            return
        raise CompileError(f"Unsupported pattern {pat!r}", pat.span)

    # -----------------------------------------------------------------------
    # Grounding Formula -> NNF Boolean IR
    # -----------------------------------------------------------------------

    def ground_formula(self, formula: Formula, env: dict[str, Any]) -> IR:
        if isinstance(formula, FormulaBool):
            return IRConst(formula.value)

        if isinstance(formula, PropVar):
            indices = [self.eval_expr(e, env) for e in formula.indices]
            vid = self.get_user_var(formula.family, indices)
            return IRLit(vid)

        if isinstance(formula, FormulaNot):
            return _negate_ir(self.ground_formula(formula.operand, env))

        if isinstance(formula, FormulaBinOp):
            left = self.ground_formula(formula.left, env)
            right = self.ground_formula(formula.right, env)
            op = formula.op
            if op == "and":
                return _make_and([left, right])
            if op == "or":
                return _make_or([left, right])
            if op == "=>":
                # A => B  <=>  not A or B
                return _make_or([_negate_ir(left), right])
            if op == "<=>":
                # Chapter 3.3: (A => B) and (B => A)
                fwd = _make_or([_negate_ir(left), right])
                bwd = _make_or([_negate_ir(right), left])
                return _make_and([fwd, bwd])
            if op == "xor":
                # A xor B  <=>  (A or B) and (not A or not B)
                c1 = _make_or([left, right])
                c2 = _make_or([_negate_ir(left), _negate_ir(right)])
                return _make_and([c1, c2])
            raise CompileError(f"Unknown formula operator {op!r}", formula.span)

        if isinstance(formula, QuantFormula):
            children: list[IR] = []
            for sub_env in self.iter_generators(formula.generators, env):
                children.append(self.ground_formula(formula.body, sub_env))
            if formula.kind == "AND":
                return _make_and(children)
            return _make_or(children)

        if isinstance(formula, AggregateFormula):
            return self._ground_aggregate(formula, env)

        raise CompileError(f"Unsupported formula node: {formula!r}")

    def _ground_aggregate(self, agg: AggregateFormula, env: dict[str, Any]) -> IR:
        grounded_items: list[IR] = []
        if agg.generators:
            for sub_env in self.iter_generators(agg.generators, env):
                for it in agg.items:
                    grounded_items.append(self.ground_formula(it, sub_env))
        else:
            for it in agg.items:
                grounded_items.append(self.ground_formula(it, env))

        kind = agg.kind
        if kind == "at_least_one":
            return _make_or(grounded_items)
        if kind == "none":
            return _make_and([_negate_ir(x) for x in grounded_items])
        if kind == "all":
            return _make_and(grounded_items)

        # For at_most_one and exactly_one, convert each item to a literal (using Tseitin if non-literal)
        lits: list[int] = []
        true_count = 0
        for item in grounded_items:
            if isinstance(item, IRConst):
                if item.value:
                    true_count += 1
                continue
            if isinstance(item, IRLit):
                lits.append(item.lit)
            else:
                # Reify complex subformula inside cardinality constraint
                lits.append(self._reify_equiv(item))

        if kind == "at_most_one":
            if true_count >= 2:
                return IRConst(False)
            if true_count == 1:
                return _make_and([IRLit(-l) for l in lits])
            if len(lits) <= 1:
                return IRConst(True)
            return IRAtMostOne(tuple(lits))

        if kind == "exactly_one":
            if true_count >= 2:
                return IRConst(False)
            if true_count == 1:
                return _make_and([IRLit(-l) for l in lits])
            if len(lits) == 0:
                return IRConst(False)
            if len(lits) == 1:
                return IRLit(lits[0])
            alo = _make_or([IRLit(l) for l in lits])
            amo = IRAtMostOne(tuple(lits))
            return _make_and([alo, amo])

        raise CompileError(f"Unknown aggregate {kind!r}", agg.span)

    # -----------------------------------------------------------------------
    # CNF Lowering (Chapters 2, 3.1, 3.2, 3.3, 8.1)
    # -----------------------------------------------------------------------

    def assert_ir(self, node: IR) -> None:
        """Assert that `node` must be true, adding CNF clauses."""
        if isinstance(node, IRConst):
            if not node.value:
                self.add_clause([])
            return

        if isinstance(node, IRLit):
            self.add_clause([node.lit])
            return

        if isinstance(node, IRAnd):
            for child in node.args:
                self.assert_ir(child)
            return

        if isinstance(node, IRAtMostOne):
            self._emit_at_most_one(node.lits)
            return

        if isinstance(node, IROr):
            self._emit_or_clause([], list(node.args))
            return

        raise AssertionError(f"Unhandled IR node in assert_ir: {node!r}")

    def _emit_or_clause(self, prefix_lits: list[int], disjuncts: list[IR]) -> None:
        """Emit CNF clauses for (prefix_lits OR disjuncts[0] OR ... OR disjuncts[-1])."""
        lits = list(prefix_lits)
        complex_terms: list[IR] = []

        for d in disjuncts:
            if isinstance(d, IRConst):
                if d.value:
                    return  # Tautology
                continue
            if isinstance(d, IRLit):
                lits.append(d.lit)
            elif isinstance(d, IROr):
                # Flatten any nested OR
                for sub in d.args:
                    if isinstance(sub, IRLit):
                        lits.append(sub.lit)
                    elif isinstance(sub, IRConst):
                        if sub.value:
                            return
                    else:
                        complex_terms.append(sub)
            else:
                complex_terms.append(d)

        if not complex_terms:
            self.add_clause(lits)
            return

        # Chapter 3.1: If there is a single IRAnd (or IRAtMostOne), distribute directly!
        # (F => AND_i X_i)  <=>  AND_i (F => X_i)
        if len(complex_terms) == 1:
            term = complex_terms[0]
            if isinstance(term, IRAnd):
                for child in term.args:
                    self._emit_or_clause(lits, [child])
                return
            if isinstance(term, IRAtMostOne):
                # Conditional at_most_one: prefix_lits OR at_most_one(term.lits)
                for i in range(len(term.lits)):
                    for j in range(i + 1, len(term.lits)):
                        self.add_clause(lits + [-term.lits[i], -term.lits[j]])
                return

        # Small distribution optimization: if total Cartesian product of AND children is <= 4,
        # distributing avoids introducing any auxiliary variables (keeps Ch. 5 XOR clauses clean!).
        if all(isinstance(t, IRAnd) and all(isinstance(c, IRLit) for c in t.args) for t in complex_terms):
            prod = 1
            for t in complex_terms:
                assert isinstance(t, IRAnd)
                prod *= len(t.args)
            if prod <= 4:
                self._distribute_small_ands(lits, complex_terms, 0)
                return

        # Chapter 3.2: Tseitin transformation with positive-polarity CSE!
        # Replace each complex disjunct C_k with a fresh internal variable t_k such that (t_k => C_k).
        for term in complex_terms:
            t = self._tseitin_pos(term)
            lits.append(t)
        self.add_clause(lits)

    def _distribute_small_ands(
        self, acc_lits: list[int], and_terms: list[IR], idx: int
    ) -> None:
        if idx == len(and_terms):
            self.add_clause(acc_lits)
            return
        term = and_terms[idx]
        assert isinstance(term, IRAnd)
        for child in term.args:
            assert isinstance(child, IRLit)
            self._distribute_small_ands(acc_lits + [child.lit], and_terms, idx + 1)

    def _tseitin_pos(self, node: IR) -> int:
        """Return an internal variable t such that (t => node), using CSE cache."""
        if isinstance(node, IRLit):
            return node.lit
        cached = self._tseitin_cache.get(node)
        if cached is not None:
            return cached
        t = self.new_aux_var("__t")
        self._tseitin_cache[node] = t
        # Assert: not t OR node  (i.e. t => node)
        self._emit_or_clause([-t], [node])
        return t

    def _reify_equiv(self, node: IR) -> int:
        """Return an internal variable t such that (t <=> node)."""
        if isinstance(node, IRLit):
            return node.lit
        t = self.new_aux_var("__eq")
        self._emit_or_clause([-t], [node])
        self._emit_or_clause([t], [_negate_ir(node)])
        return t

    def _emit_at_most_one(self, lits: tuple[int, ...]) -> None:
        """Emit CNF for at_most_one using Chapter 2 (pairwise) or Chapter 8.1 (sequential)."""
        x = len(lits)
        if x <= 1:
            return
        use_seq = (
            self.amo_encoding == "sequential" and x >= 3
        ) or (
            self.amo_encoding == "auto" and x > 4
        )
        if not use_seq:
            # Chapter 2 pairwise encoding: O(x^2) clauses, 0 auxiliary variables
            for i in range(x):
                for j in range(i + 1, x):
                    self.add_clause([-lits[i], -lits[j]])
            return

        # Chapter 8.1 efficient sequential counter encoding:
        #   X = { l_1, ..., l_x } U { r_2, ..., r_{x-1} }   (x - 2 new variables)
        #   F = (not l_1 or not l_2) and (l_1 => r_2) and (l_2 => r_2)
        #       and AND_{3 <= j <= x} (not r_{j-1} or not l_j)
        #       and AND_{3 <= j < x}  (r_{j-1} => r_j)
        #       and AND_{3 <= j < x}  (l_j => r_j)
        # Total clauses: 3 + (x - 2) + 2*(x - 3) = 3x - 5 < 3x clauses (all 2-CNF & Horn!)
        r: dict[int, int] = {}
        for j in range(2, x):  # j = 2 .. x - 1 (1-based indexing matching paper)
            r[j] = self.new_aux_var("__r")

        # 1-based l_j = lits[j - 1]
        self.add_clause([-lits[0], -lits[1]])
        self.add_clause([-lits[0], r[2]])
        self.add_clause([-lits[1], r[2]])

        for j in range(3, x + 1):
            self.add_clause([-r[j - 1], -lits[j - 1]])
        for j in range(3, x):
            self.add_clause([-r[j - 1], r[j]])
            self.add_clause([-lits[j - 1], r[j]])


def compile_program(
    program: Program,
    instance: InstanceData,
    cli_params: Optional[dict[str, Any]] = None,
    amo_encoding: str = "auto",
) -> CNFInstance:
    compiler = Compiler(instance=instance, cli_params=cli_params, amo_encoding=amo_encoding)
    return compiler.compile(program)
