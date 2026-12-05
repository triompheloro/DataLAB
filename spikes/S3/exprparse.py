# SPDX-License-Identifier: AGPL-3.0-or-later
"""Lexer and parser of the expression language, for the subset spike S3 needs.

Follows the grammar of expression-language.md ("Grammar"): precedence from the loosest,
comparison, `&`, additive, multiplicative, `^` (left to right), unary sign, postfix `%`.
Nodes are tuples: ("num", value), ("str", text), ("bool", value), ("empty",),
("col", dataset | None, name), ("call", NAME, [args]), ("bin", op, left, right),
("neg", node), ("pct", node).
"""

import re

Node = tuple  # type: ignore[type-arg]


class CompileError(Exception):
    """A rejected expression; `code` is a stable short name the reference suite expects."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


TOKEN = re.compile(
    r"""\s+|/\*.*?\*/|//[^\n]*
    |(?P<num>\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+)
    |(?P<str>"(?:[^"]|"")*")
    |(?P<br>\[(?:[^\]]|\]\])*\])
    |(?P<qid>'(?:[^']|'')*')
    |(?P<id>[A-Za-z_][A-Za-z_0-9.]*)
    |(?P<op><=|>=|<>|[=<>+\-*/^&%(),])""",
    re.VERBOSE | re.DOTALL,
)


def tokenize(text: str) -> list[tuple[str, str]]:
    tokens = []
    pos = 0
    text = text.strip()
    if text.startswith("="):
        text = text[1:]
    while pos < len(text):
        match = TOKEN.match(text, pos)
        if not match:
            raise CompileError("E_SYNTAX", f"unexpected character {text[pos]!r} at {pos}")
        pos = match.end()
        if match.lastgroup:
            tokens.append((match.lastgroup, match.group(match.lastgroup)))
    return tokens


class Parser:
    def __init__(self, text: str) -> None:
        self.tokens = tokenize(text)
        self.pos = 0

    def peek(self) -> tuple[str, str] | None:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def take(self) -> tuple[str, str]:
        token = self.peek()
        if token is None:
            raise CompileError("E_SYNTAX", "unexpected end of expression")
        self.pos += 1
        return token

    def accept(self, *ops: str) -> str | None:
        token = self.peek()
        if token and token[0] == "op" and token[1] in ops:
            self.pos += 1
            return token[1]
        return None

    def expect(self, op: str) -> None:
        if not self.accept(op):
            raise CompileError("E_SYNTAX", f"expected {op!r}")

    def parse(self) -> Node:
        node = self.comparison()
        if self.peek() is not None:
            raise CompileError("E_SYNTAX", f"unexpected token {self.peek()[1]!r}")  # type: ignore[index]
        return node

    def _binary(self, ops: tuple[str, ...], inner: object) -> Node:
        node = inner()  # type: ignore[operator]
        while (op := self.accept(*ops)) is not None:
            node = ("bin", op, node, inner())  # type: ignore[operator]
        return node

    def comparison(self) -> Node:
        return self._binary(("=", "<>", "<=", ">=", "<", ">"), self.concat)

    def concat(self) -> Node:
        return self._binary(("&",), self.additive)

    def additive(self) -> Node:
        return self._binary(("+", "-"), self.term)

    def term(self) -> Node:
        return self._binary(("*", "/"), self.power)

    def power(self) -> Node:
        return self._binary(("^",), self.unary)

    def unary(self) -> Node:
        if self.accept("-"):
            return ("neg", self.unary())
        if self.accept("+"):
            return self.unary()
        node = self.primary()
        while self.accept("%"):
            node = ("pct", node)
        return node

    def primary(self) -> Node:
        kind, value = self.take()
        if kind == "num":
            return ("num", float(value) if re.search(r"[.eE]", value) else int(value))
        if kind == "str":
            return ("str", value[1:-1].replace('""', '"'))
        if kind == "br":
            return ("col", None, value[1:-1].replace("]]", "]"))
        if kind == "qid":
            return self.after_dataset(value[1:-1].replace("''", "'"))
        if kind == "id":
            if self.accept("("):
                return self.call(value)
            if value.upper() in ("TRUE", "FALSE"):
                return ("bool", value.upper() == "TRUE")
            return self.after_dataset(value)
        if kind == "op" and value == "(":
            node = self.comparison()
            self.expect(")")
            return node
        raise CompileError("E_SYNTAX", f"unexpected token {value!r}")

    def after_dataset(self, dataset: str) -> Node:
        token = self.peek()
        if token and token[0] == "br":
            self.pos += 1
            return ("col", dataset, token[1][1:-1].replace("]]", "]"))
        return ("name", dataset)

    def call(self, name: str) -> Node:
        args: list[Node] = []
        if self.accept(")"):
            return ("call", name.upper(), ())
        while True:
            token = self.peek()
            if token and token[0] == "op" and token[1] in (",", ")"):
                args.append(("empty",))
            else:
                args.append(self.comparison())
            if self.accept(")"):
                return ("call", name.upper(), tuple(args))
            self.expect(",")


def parse(text: str) -> Node:
    return Parser(text).parse()


def walk(node: Node):  # type: ignore[no-untyped-def]
    """Every node of the tree, parents first."""
    yield node
    kind = node[0]
    if kind == "call":
        for child in node[2]:
            yield from walk(child)
    elif kind == "bin":
        yield from walk(node[2])
        yield from walk(node[3])
    elif kind in ("neg", "pct"):
        yield from walk(node[1])
