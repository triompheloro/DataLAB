# SPDX-License-Identifier: AGPL-3.0-or-later
"""Python for the generators and matchers of step types, the part of the contract that the
notebook milestone fills in per type (steps.md, "Generation and matching"; WP-M2-24).

Matching works on the syntax tree of the standard `ast` module, which also is the parser that
reads the edited code, so no further gate is needed. Code is only parsed here, never run: user
code runs only in a sandbox.
"""

import ast
import json
import math
from collections.abc import Callable, Mapping
from typing import Any, Final

from datalab_query.codegen.context import Context
from datalab_query.codegen.errors import refuse

MAX_CHARS: Final = 100_000


def string(value: str) -> str:
    """A string constant, double-quoted, as typed (the characters are not escaped to ASCII)."""
    return json.dumps(value, ensure_ascii=False)


def value(item: Any) -> str:
    if isinstance(item, float) and not math.isfinite(item):
        raise ValueError("a number that is not finite is not a constant of the generated code")
    return string(item) if isinstance(item, str) else repr(item)


def finish(code: str) -> str:
    """The code of a generator, made final: line ends as `\\n`, no trailing space, no blank line
    at either end."""
    text = "\n".join(line.rstrip() for line in code.replace("\r\n", "\n").split("\n"))
    return text.strip("\n")


def parse_module(code: str) -> list[ast.stmt]:
    """The statements of the code, or a refusal (too long, a syntax error, a null byte)."""
    if len(code) > MAX_CHARS:
        raise refuse("python_too_large")
    try:
        return ast.parse(code).body
    except SyntaxError, ValueError, RecursionError, MemoryError:
        raise refuse("python_syntax") from None


class _SortKeywords(ast.NodeTransformer):
    """Keyword arguments in alphabetical order: their order does not change a call."""

    def visit_Call(self, node: ast.Call) -> ast.AST:
        self.generic_visit(node)
        node.keywords.sort(key=lambda keyword: keyword.arg or "")
        return node


def canonical(code: str, context: Context | None = None) -> list[str]:
    """The canonical form: the statements as trees without positions, formatting and comments
    gone, keyword arguments sorted and the imports that open the code in alphabetical order (they
    do not depend on each other)."""
    body = [_SortKeywords().visit(statement) for statement in parse_module(code)]
    head = 0
    while head < len(body) and isinstance(body[head], (ast.Import, ast.ImportFrom)):
        head += 1
    dumps = [ast.dump(statement, annotate_fields=False) for statement in body]
    return [*sorted(dumps[:head]), *dumps[head:]]


def name_is(node: ast.AST | None, name: str) -> bool:
    return isinstance(node, ast.Name) and node.id == name


def constant_text(node: ast.expr) -> str:
    if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
        raise refuse("not_a_string")
    return node.value


def constant_number(node: ast.expr) -> int | float:
    negative = isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub)
    inner = node.operand if isinstance(node, ast.UnaryOp) else node
    if (
        not isinstance(inner, ast.Constant)
        or isinstance(inner.value, bool)
        or not isinstance(inner.value, (int, float))
        or (isinstance(node, ast.UnaryOp) and not negative)
    ):
        raise refuse("not_a_number")
    return -inner.value if negative else inner.value


Reader = Callable[[ast.expr], Any]


def call_arguments(
    call: ast.Call, readers: Mapping[str, Reader], positional: int = 0
) -> dict[str, Any]:
    """The keyword arguments of a call, each read by its function; exactly these, once each."""
    if len(call.args) != positional or any(keyword.arg is None for keyword in call.keywords):
        raise refuse("unexpected_arguments")
    names = [keyword.arg or "" for keyword in call.keywords]
    if sorted(names) != sorted(readers) or len(set(names)) != len(names):
        raise refuse("unexpected_arguments")
    return {
        name: readers[name](keyword.value)
        for name, keyword in zip(names, call.keywords, strict=True)
    }


__all__ = [
    "call_arguments",
    "canonical",
    "constant_number",
    "constant_text",
    "finish",
    "name_is",
    "parse_module",
    "string",
    "value",
]
