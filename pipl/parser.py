"""Lexer and recursive-descent parser for the .sat DSL."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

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
    LetDecl,
    ParamDecl,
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


class ParseError(SyntaxError):
    def __init__(self, message: str, span: Span):
        super().__init__(f"Parse error at line {span.line}, col {span.col}: {message}")
        self.span = span


@dataclass(frozen=True)
class Token:
    kind: str
    value: str
    span: Span


KEYWORDS = {
    "problem",
    "param",
    "let",
    "show",
    "AND",
    "OR",
    "forall",
    "exists",
    "and",
    "or",
    "not",
    "xor",
    "in",
    "as",
    "where",
    "true",
    "false",
    "union",
    "intersect",
    "diff",
    "at_most_one",
    "at_least_one",
    "exactly_one",
    "none",
    "all",
}

AGGREGATE_KINDS = {"at_most_one", "at_least_one", "exactly_one", "none", "all"}


def tokenize(source: str) -> list[Token]:
    tokens: list[Token] = []
    i = 0
    n = len(source)
    line = 1
    col = 1

    def advance(k: int = 1) -> None:
        nonlocal i, line, col
        for _ in range(k):
            if source[i] == "\n":
                line += 1
                col = 1
            else:
                col += 1
            i += 1

    while i < n:
        ch = source[i]

        # Whitespace
        if ch in " \t\r\n":
            advance()
            continue

        # Comments: # ... or // ...
        if ch == "#" or (ch == "/" and i + 1 < n and source[i + 1] == "/"):
            # Distinguish integer division '//' from line comment?
            # Wait: '//' is a C-style comment only if '#' is comment; let's keep '//' for integer division
            # and '#' for comments! Wait: check if '//' at start of line or after whitespace:
            # Actually, using '#' for comments (Python/shell style) avoids any ambiguity with '//' integer division!
            if ch == "#":
                while i < n and source[i] != "\n":
                    advance()
                continue

        span = Span(line, col)

        # String literals
        if ch in ("'", '"'):
            quote = ch
            advance()
            buf = []
            while i < n and source[i] != quote:
                if source[i] == "\\" and i + 1 < n:
                    advance()
                    buf.append(source[i])
                    advance()
                else:
                    buf.append(source[i])
                    advance()
            if i >= n:
                raise ParseError("Unterminated string literal", span)
            advance()
            tokens.append(Token("STR", "".join(buf), span))
            continue

        # Numbers
        if ch.isdigit():
            start = i
            while i < n and source[i].isdigit():
                advance()
            tokens.append(Token("INT", source[start:i], span))
            continue

        # Identifiers / Keywords
        if ch.isalpha() or ch == "_":
            start = i
            while i < n and (source[i].isalnum() or source[i] == "_"):
                advance()
            word = source[start:i]
            kind = word if word in KEYWORDS else "IDENT"
            tokens.append(Token(kind, word, span))
            continue

        # Multi-char operators
        three = source[i : i + 3]
        if three in ("<=>", "<->"):
            tokens.append(Token("<=>", three, span))
            advance(3)
            continue

        two = source[i : i + 2]
        if two in ("=>", "->", "==", "!=", "<=", ">=", "..", "//", "/\\", "\\/"):
            norm = {"->": "=>", "/\\": "and", "\\/": "or"}.get(two, two)
            tokens.append(Token(norm, two, span))
            advance(2)
            continue

        # Single-char punctuation / operators
        single_map = {
            "(": "(",
            ")": ")",
            "[": "[",
            "]": "]",
            "{": "{",
            "}": "}",
            ",": ",",
            ";": ";",
            "|": "|",
            "=": "=",
            "<": "<",
            ">": ">",
            "+": "+",
            "-": "-",
            "*": "*",
            "/": "/",
            "%": "%",
            "!": "!",
            "~": "!",
            "&": "&",
            "\\": "\\",
            "^": "^",
        }
        if ch in single_map:
            tokens.append(Token(single_map[ch], ch, span))
            advance()
            continue

        raise ParseError(f"Unexpected character {ch!r}", span)

    tokens.append(Token("EOF", "", Span(line, col)))
    return tokens


class Parser:
    def __init__(self, tokens: list[Token]):
        self.tokens = tokens
        self.pos = 0

    def peek(self, offset: int = 0) -> Token:
        idx = self.pos + offset
        if idx >= len(self.tokens):
            return self.tokens[-1]
        return self.tokens[idx]

    def at(self, *kinds: str) -> bool:
        return self.peek().kind in kinds

    def eat(self, kind: str) -> Token:
        tok = self.peek()
        if tok.kind != kind:
            raise ParseError(f"Expected {kind!r}, got {tok.kind!r} ({tok.value!r})", tok.span)
        self.pos += 1
        return tok

    def match(self, *kinds: str) -> Optional[Token]:
        if self.peek().kind in kinds:
            tok = self.peek()
            self.pos += 1
            return tok
        return None

    # -----------------------------------------------------------------------
    # Program & Statements
    # -----------------------------------------------------------------------

    def parse_program(self) -> Program:
        prog = Program()
        while not self.at("EOF"):
            if self.at(";"):
                self.eat(";")
                continue
            if self.at("problem"):
                self.eat("problem")
                name_tok = self.eat("IDENT")
                self.eat(";")
                prog.name = name_tok.value
            elif self.at("param"):
                prog.params.append(self.parse_param())
            elif self.at("let"):
                prog.lets.append(self.parse_let())
            elif self.at("show"):
                self.eat("show")
                prog.shows.append(self.eat("IDENT").value)
                while self.match(","):
                    prog.shows.append(self.eat("IDENT").value)
                self.eat(";")
            else:
                f = self.parse_formula()
                self.eat(";")
                prog.formulas.append(f)
        return prog

    def parse_param(self) -> ParamDecl:
        tok = self.eat("param")
        name = self.eat("IDENT").value
        default: Optional[Expr] = None
        if self.match("="):
            default = self.parse_expr()
        self.eat(";")
        return ParamDecl(name=name, default=default, span=tok.span)

    def parse_let(self) -> LetDecl:
        tok = self.eat("let")
        name = self.eat("IDENT").value
        self.eat("=")
        value = self.parse_expr()
        self.eat(";")
        return LetDecl(name=name, value=value, span=tok.span)

    # -----------------------------------------------------------------------
    # Formulas (precedence: <=> < => < or < xor < and < not < atom)
    # -----------------------------------------------------------------------

    def parse_formula(self) -> Formula:
        return self.parse_iff()

    def parse_iff(self) -> Formula:
        left = self.parse_implies()
        while self.at("<=>"):
            tok = self.eat("<=>")
            right = self.parse_implies()
            left = FormulaBinOp(op="<=>", left=left, right=right, span=tok.span)
        return left

    def parse_implies(self) -> Formula:
        left = self.parse_f_or()
        if self.at("=>"):
            tok = self.eat("=>")
            right = self.parse_implies()  # right-associative
            return FormulaBinOp(op="=>", left=left, right=right, span=tok.span)
        return left

    def parse_f_or(self) -> Formula:
        left = self.parse_f_xor()
        while self.at("or", "|"):
            tok = self.peek()
            self.pos += 1
            right = self.parse_f_xor()
            left = FormulaBinOp(op="or", left=left, right=right, span=tok.span)
        return left

    def parse_f_xor(self) -> Formula:
        left = self.parse_f_and()
        while self.at("xor", "^"):
            tok = self.peek()
            self.pos += 1
            right = self.parse_f_and()
            left = FormulaBinOp(op="xor", left=left, right=right, span=tok.span)
        return left

    def parse_f_and(self) -> Formula:
        left = self.parse_f_not()
        while self.at("and", "&"):
            tok = self.peek()
            self.pos += 1
            right = self.parse_f_not()
            left = FormulaBinOp(op="and", left=left, right=right, span=tok.span)
        return left

    def parse_f_not(self) -> Formula:
        if self.at("not", "!"):
            tok = self.peek()
            self.pos += 1
            return FormulaNot(operand=self.parse_f_not(), span=tok.span)
        return self.parse_f_atom()

    def parse_f_atom(self) -> Formula:
        tok = self.peek()

        # Quantifiers: AND (...) body / OR (...) body / forall / exists
        if tok.kind in ("AND", "OR", "forall", "exists"):
            self.pos += 1
            kind = "AND" if tok.kind in ("AND", "forall") else "OR"
            self.eat("(")
            gens = self.parse_generators(")")
            self.eat(")")
            body = self.parse_formula()
            return QuantFormula(kind=kind, generators=gens, body=body, span=tok.span)

        # Aggregates: at_most_one / at_least_one / exactly_one / none / all
        if tok.kind in AGGREGATE_KINDS:
            return self.parse_aggregate()

        # Parenthesized formula
        if tok.kind == "(":
            self.eat("(")
            inner = self.parse_formula()
            self.eat(")")
            return inner

        # Boolean literals
        if tok.kind == "true":
            self.pos += 1
            return FormulaBool(value=True, span=tok.span)
        if tok.kind == "false":
            self.pos += 1
            return FormulaBool(value=False, span=tok.span)

        # Unnamed tuple variable: [e1, e2, ...]
        if tok.kind == "[":
            self.eat("[")
            indices = self.parse_expr_list("]")
            self.eat("]")
            return PropVar(family=None, indices=indices, span=tok.span)

        # Named propositional variable: name[e1, e2, ...]
        if tok.kind == "IDENT":
            self.pos += 1
            if self.match("["):
                indices = self.parse_expr_list("]")
                self.eat("]")
                return PropVar(family=tok.value, indices=indices, span=tok.span)
            # 0-ary named propositional variable
            return PropVar(family=tok.value, indices=[], span=tok.span)

        raise ParseError(
            f"Unexpected token {tok.kind!r} ({tok.value!r}) in formula", tok.span
        )

    def parse_aggregate(self) -> AggregateFormula:
        tok = self.peek()
        kind = tok.kind
        self.pos += 1
        self.eat("{")
        items: list[Formula] = []
        generators: list[Generator] = []
        if not self.at("}"):
            items.append(self.parse_aggregate_item())
            while self.match(","):
                if self.at("}", "|"):
                    break
                items.append(self.parse_aggregate_item())
            if self.match("|"):
                generators = self.parse_generators("}")
        self.eat("}")
        return AggregateFormula(kind=kind, items=items, generators=generators, span=tok.span)

    def parse_aggregate_item(self) -> Formula:
        # Inside `{ item1, item2 | gens }`, `|` is the comprehension separator,
        # NOT formula disjunction! So parse up to `and`/`xor`/`not`/atom (parenthesize `or` if needed).
        return self.parse_f_xor()

    # -----------------------------------------------------------------------
    # Generators:  pat in domain [where cond], ...
    # -----------------------------------------------------------------------

    def parse_generators(self, stop_tok: str) -> list[Generator]:
        gens: list[Generator] = []
        while not self.at(stop_tok, "EOF"):
            gens.append(self.parse_generator())
            if not self.match(","):
                break
        return gens

    def parse_generator(self) -> Generator:
        span = self.peek().span
        pat = self.parse_pattern()
        self.eat("in")
        domain = self.parse_expr()
        guard: Optional[Expr] = None
        if self.match("where"):
            guard = self.parse_expr()
        return Generator(pattern=pat, domain=domain, guard=guard, span=span)

    def parse_pattern(self) -> Pattern:
        tok = self.peek()
        if tok.kind == "{":
            self.eat("{")
            u = self.eat("IDENT").value
            self.eat(",")
            v = self.eat("IDENT").value
            self.eat("}")
            alias: Optional[str] = None
            if self.match("as"):
                alias = self.eat("IDENT").value
            return EdgePattern(u=u, v=v, alias=alias, span=tok.span)

        if tok.kind == "(":
            self.eat("(")
            names = [self.eat("IDENT").value]
            while self.match(","):
                names.append(self.eat("IDENT").value)
            self.eat(")")
            alias = None
            if self.match("as"):
                alias = self.eat("IDENT").value
            return TuplePattern(names=names, alias=alias, span=tok.span)

        name = self.eat("IDENT").value
        return VarPattern(name=name, span=tok.span)

    # -----------------------------------------------------------------------
    # Scalar / Set / Condition Expressions
    # Precedence: or < and < not < comparison/in < range(..) < set ops < +- < */% < unary < postfix < atom
    # -----------------------------------------------------------------------

    def parse_expr(self) -> Expr:
        return self.parse_e_or()

    def parse_e_or(self) -> Expr:
        left = self.parse_e_and()
        while self.at("or"):
            tok = self.eat("or")
            right = self.parse_e_and()
            left = BinOp(op="or", left=left, right=right, span=tok.span)
        return left

    def parse_e_and(self) -> Expr:
        left = self.parse_e_not()
        while self.at("and"):
            tok = self.eat("and")
            right = self.parse_e_not()
            left = BinOp(op="and", left=left, right=right, span=tok.span)
        return left

    def parse_e_not(self) -> Expr:
        if self.at("not", "!"):
            tok = self.peek()
            self.pos += 1
            return UnaryOp(op="not", operand=self.parse_e_not(), span=tok.span)
        return self.parse_e_cmp()

    def parse_e_cmp(self) -> Expr:
        left = self.parse_e_range()
        # Support chained comparisons like `1 <= i <= n` and `x not in S`
        cmp_ops = ("==", "!=", "<", "<=", ">", ">=", "in")
        comparisons: list[tuple[str, Expr, Span]] = []
        while True:
            if self.at(*cmp_ops):
                tok = self.peek()
                self.pos += 1
                right = self.parse_e_range()
                comparisons.append((tok.kind, right, tok.span))
            elif self.at("not") and self.peek(1).kind == "in":
                tok = self.eat("not")
                self.eat("in")
                right = self.parse_e_range()
                comparisons.append(("not in", right, tok.span))
            else:
                break

        if not comparisons:
            return left
        if len(comparisons) == 1:
            op, right, span = comparisons[0]
            return BinOp(op=op, left=left, right=right, span=span)

        # Desugar chained comparison `a < b <= c` -> `(a < b) and (b <= c)`
        prev = left
        acc: Optional[Expr] = None
        for op, right, span in comparisons:
            part = BinOp(op=op, left=prev, right=right, span=span)
            acc = part if acc is None else BinOp(op="and", left=acc, right=part, span=span)
            prev = right
        assert acc is not None
        return acc

    def parse_e_range(self) -> Expr:
        left = self.parse_e_set()
        if self.at(".."):
            tok = self.eat("..")
            right = self.parse_e_set()
            return RangeExpr(start=left, end=right, span=tok.span)
        return left

    def parse_e_set(self) -> Expr:
        left = self.parse_e_add()
        while self.at("union", "intersect", "diff", "\\"):
            tok = self.peek()
            self.pos += 1
            op = "diff" if tok.kind == "\\" else tok.kind
            right = self.parse_e_add()
            left = BinOp(op=op, left=left, right=right, span=tok.span)
        return left

    def parse_e_add(self) -> Expr:
        left = self.parse_e_mul()
        while self.at("+", "-"):
            tok = self.peek()
            self.pos += 1
            right = self.parse_e_mul()
            left = BinOp(op=tok.kind, left=left, right=right, span=tok.span)
        return left

    def parse_e_mul(self) -> Expr:
        left = self.parse_e_unary()
        while self.at("*", "//", "/", "%"):
            tok = self.peek()
            self.pos += 1
            right = self.parse_e_unary()
            left = BinOp(op=tok.kind, left=left, right=right, span=tok.span)
        return left

    def parse_e_unary(self) -> Expr:
        if self.at("-"):
            tok = self.eat("-")
            return UnaryOp(op="-", operand=self.parse_e_unary(), span=tok.span)
        if self.at("+"):
            self.eat("+")
            return self.parse_e_unary()
        return self.parse_e_postfix()

    def parse_e_postfix(self) -> Expr:
        expr = self.parse_e_atom()
        while True:
            if self.match("["):
                indices = self.parse_expr_list("]")
                self.eat("]")
                expr = IndexExpr(target=expr, indices=indices, span=expr.span)
            else:
                break
        return expr

    def parse_e_atom(self) -> Expr:
        tok = self.peek()

        if tok.kind == "INT":
            self.pos += 1
            return IntLit(value=int(tok.value), span=tok.span)

        if tok.kind == "STR":
            self.pos += 1
            return StrLit(value=tok.value, span=tok.span)

        if tok.kind == "true":
            self.pos += 1
            return BoolLit(value=True, span=tok.span)

        if tok.kind == "false":
            self.pos += 1
            return BoolLit(value=False, span=tok.span)

        # Cardinality: |expr|
        if tok.kind == "|":
            self.eat("|")
            target = self.parse_e_set()
            self.eat("|")
            return CardExpr(target=target, span=tok.span)

        # Parenthesized expression or tuple literal `(a, b, ...)`
        if tok.kind == "(":
            self.eat("(")
            if self.at(")"):
                self.eat(")")
                return TupleLit(elements=[], span=tok.span)
            first = self.parse_expr()
            if self.match(","):
                elems = [first]
                if not self.at(")"):
                    elems.append(self.parse_expr())
                    while self.match(","):
                        if self.at(")"):
                            break
                        elems.append(self.parse_expr())
                self.eat(")")
                return TupleLit(elements=elems, span=tok.span)
            self.eat(")")
            return first

        # Set literal `{ a, b }` or set comprehension `{ expr | gens }`
        if tok.kind == "{":
            self.eat("{")
            if self.at("}"):
                self.eat("}")
                return SetLit(elements=[], span=tok.span)
            first = self.parse_expr()
            if self.match("|"):
                gens = self.parse_generators("}")
                self.eat("}")
                return SetComp(element=first, generators=gens, span=tok.span)
            elems = [first]
            while self.match(","):
                if self.at("}"):
                    break
                elems.append(self.parse_expr())
            self.eat("}")
            return SetLit(elements=elems, span=tok.span)

        # Identifier or function call `f(args...)`
        if tok.kind == "IDENT":
            self.pos += 1
            if self.match("("):
                args = self.parse_expr_list(")")
                self.eat(")")
                return CallExpr(name=tok.value, args=args, span=tok.span)
            return Ident(name=tok.value, span=tok.span)

        raise ParseError(
            f"Unexpected token {tok.kind!r} ({tok.value!r}) in expression", tok.span
        )

    def parse_expr_list(self, stop_tok: str) -> list[Expr]:
        exprs: list[Expr] = []
        if not self.at(stop_tok):
            exprs.append(self.parse_expr())
            while self.match(","):
                if self.at(stop_tok):
                    break
                exprs.append(self.parse_expr())
        return exprs


def parse_sat(source: str) -> Program:
    tokens = tokenize(source)
    parser = Parser(tokens)
    return parser.parse_program()
