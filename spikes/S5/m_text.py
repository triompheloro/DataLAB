# SPDX-License-Identifier: AGPL-3.0-or-later
"""Technique "text": normalise and compare.

The code is cut into tokens; comments and white space are dropped, SQL keywords are put in upper
case, Python strings are written with double quotes. The parameters are read off the token list
loosely. Then the code is generated again from those parameters, normalised the same way, and the
two token lists are compared: the code is accepted only if they are equal.
"""

import ast
import io
import json
import re
import tokenize
from typing import Any

from common import NoMatch, refuse
from gen import generate

SQL_TOKEN = re.compile(
    r"""(?P<comment>--[^\n]*|/\*.*?\*/)
      |(?P<str>'(?:[^']|'')*')
      |(?P<qid>"(?:[^"]|"")*")
      |(?P<ph>\{\w+\})
      |(?P<num>\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|\.\d+)
      |(?P<word>[A-Za-z_]\w*)
      |(?P<op><>|!=|>=|<=|[(),=<>*.;+\-])
      |(?P<space>\s+)
      |(?P<other>.)""",
    re.VERBOSE | re.DOTALL,
)
PY_STRING = r'"(?:[^"\\]|\\.)*"'


def sql_tokens(code: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for m in SQL_TOKEN.finditer(code):
        kind = m.lastgroup or "other"
        text = m.group()
        if kind in ("comment", "space"):
            continue
        if kind == "word":
            text = text.upper()
        elif text == "!=":
            text = "<>"
        out.append((kind, text))
    while out and out[-1][1] == ";":
        out.pop()
    return out


def py_tokens(code: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    skip = {
        tokenize.COMMENT,
        tokenize.NL,
        tokenize.ENCODING,
        tokenize.INDENT,
        tokenize.DEDENT,
        tokenize.ENDMARKER,
    }
    try:
        for tok in tokenize.generate_tokens(io.StringIO(code).readline):
            if tok.type in skip:
                continue
            if tok.type == tokenize.NEWLINE or tok.string == ";":
                out.append(("sep", ";"))
            elif tok.type == tokenize.STRING:
                value = ast.literal_eval(tok.string)
                out.append(
                    (
                        "str",
                        json.dumps(value, ensure_ascii=False)
                        if isinstance(value, str)
                        else tok.string,
                    )
                )
            else:
                out.append(("tok", tok.string))
    except (tokenize.TokenError, SyntaxError, ValueError, IndentationError) as error:
        raise refuse(f"tokens: {error}") from error
    collapsed = [
        t for i, t in enumerate(out) if not (t[1] == ";" and (i == 0 or out[i - 1][1] == ";"))
    ]
    while collapsed and collapsed[-1][1] == ";":
        collapsed.pop()
    return collapsed


def texts(tokens: list[tuple[str, str]]) -> list[str]:
    return [t for _, t in tokens]


# ---- reading values off tokens ----------------------------------------------------------------


def unquote(token: str) -> str:
    return token[1:-1].replace(token[0] * 2, token[0])


def sql_value(tokens: list[tuple[str, str]]) -> Any:
    sign = 1
    if len(tokens) == 2 and tokens[0][1] == "-":
        sign, tokens = -1, tokens[1:]
    if len(tokens) != 1:
        raise refuse("not a literal")
    kind, text = tokens[0]
    if kind == "str" and sign == 1:
        return unquote(text)
    if kind != "num":
        raise refuse("not a literal")
    return sign * (int(text) if text.isdigit() else float(text))


def split_top(
    tokens: list[tuple[str, str]], separators: set[str]
) -> tuple[list[list[tuple[str, str]]], set[str]]:
    parts: list[list[tuple[str, str]]] = [[]]
    found: set[str] = set()
    depth = 0
    for token in tokens:
        text = token[1]
        depth += (text == "(") - (text == ")")
        if depth == 0 and token[0] not in ("str", "qid") and text in separators:
            found.add(text)
            parts.append([])
        else:
            parts[-1].append(token)
    if depth != 0:
        raise refuse("unbalanced parentheses")
    return parts, found


def sql_leaf(tokens: list[tuple[str, str]]) -> dict[str, Any]:
    if not tokens or tokens[0][0] != "qid":
        raise refuse("a condition starts with a column")
    field, rest = unquote(tokens[0][1]), tokens[1:]
    words = texts(rest)
    if words == ["IS", "NULL"]:
        return {"field": field, "op": "is_null"}
    if words == ["IS", "NOT", "NULL"]:
        return {"field": field, "op": "not_null"}
    if words and words[0] == "IN" and words[1:2] == ["("] and words[-1] == ")":
        items, _ = split_top(rest[2:-1], {","})
        return {"field": field, "op": "in", "value": [sql_value(i) for i in items]}
    ops = {"=": "eq", "<>": "ne", ">": "gt", ">=": "ge", "<": "lt", "<=": "le"}
    if words and words[0] in ops:
        return {"field": field, "op": ops[words[0]], "value": sql_value(rest[1:])}
    raise refuse("not a comparison")


def sql_condition(tokens: list[tuple[str, str]]) -> dict[str, Any]:
    parts, found = split_top(tokens, {"AND", "OR"})
    if len(found) > 1:
        raise refuse("AND and OR mixed without parentheses")
    if not found:
        inner = parts[0]
        if inner and inner[0][1] == "(" and inner[-1][1] == ")":
            return sql_condition(inner[1:-1])
        return sql_leaf(inner)
    return {("all" if found == {"AND"} else "any"): [sql_condition(p) for p in parts]}


# ---- the SQL step types -----------------------------------------------------------------------


def split_at(
    tokens: list[tuple[str, str]], word: str
) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    for i, (kind, text) in enumerate(tokens):
        if kind == "word" and text == word:
            return tokens[:i], tokens[i + 1 :]
    raise refuse(f"no {word}")


def extract_filter(tokens: list[tuple[str, str]], context: dict[str, Any]) -> dict[str, Any]:
    if texts(tokens[:5]) != ["SELECT", "*", "FROM", "{input}", "WHERE"]:
        raise refuse("not SELECT * FROM {input} WHERE")
    return {"condition": sql_condition(tokens[5:])}


def select_items(tokens: list[tuple[str, str]]) -> list[list[tuple[str, str]]]:
    head, _ = split_at(tokens, "FROM")
    items, _ = split_top(head[1:], {","})
    return items


def agg_call(item: list[tuple[str, str]]) -> tuple[str, list[tuple[str, str]], str]:
    """FUNC ( ARGUMENT ) AS "alias": the function, the argument tokens and the alias."""
    words = texts(item)
    if (
        len(words) < 6
        or words[1] != "("
        or words[-3] != ")"
        or words[-2] != "AS"
        or item[-1][0] != "qid"
    ):
        raise refuse("not FUNC(...) AS alias")
    return words[0], item[2:-3], unquote(item[-1][1])


def extract_group(tokens: list[tuple[str, str]], context: dict[str, Any]) -> dict[str, Any]:
    keys, aggs = [], []
    for item in select_items(tokens):
        if len(item) == 1 and item[0][0] == "qid":
            keys.append(unquote(item[0][1]))
            continue
        func, arg, alias = agg_call(item)
        names = {"SUM": "sum", "AVG": "avg", "MIN": "min", "MAX": "max", "COUNT": "count"}
        if func not in names:
            raise refuse("unknown function")
        column: str | None = None
        if texts(arg) == ["*"]:
            pass
        elif len(arg) == 2 and arg[0][1] == "DISTINCT" and arg[1][0] == "qid":
            func, column = "COUNT_DISTINCT", unquote(arg[1][1])
        elif len(arg) == 1 and arg[0][0] == "qid":
            column = unquote(arg[0][1])
        else:
            raise refuse("argument")
        aggs.append({"column": column, "func": names.get(func, "count_distinct"), "as": alias})
    return {"by": keys, "aggs": aggs}


JOIN_WORDS = {("INNER",): "inner", ("LEFT",): "left", ("RIGHT",): "right", ("FULL",): "full"}


def extract_join(tokens: list[tuple[str, str]], context: dict[str, Any]) -> dict[str, Any]:
    left, right = context["inputs"]
    head, rest = split_at(tokens, "FROM")
    if texts(head[:4]) != ["SELECT", "L", ".", "*"]:
        raise refuse("not SELECT l.*")
    bring = []
    for item in split_top(head[4:], {","})[0][1:]:
        if len(item) != 3 or texts(item[:2]) != ["R", "."] or item[2][0] != "qid":
            raise refuse("not r.column")
        bring.append(unquote(item[2][1]))
    words = texts(rest)
    if words[:4] != ["{" + left + "}", "AS", "L", words[3]] or words[4:5] != ["JOIN"]:
        raise refuse("not FROM {left} AS l <kind> JOIN")
    kind = JOIN_WORDS.get((words[3],))
    on_at = words.index("ON") if "ON" in words else -1
    if kind is None or words[5:8] != ["{" + right + "}", "AS", "R"] or on_at != 8:
        raise refuse("not {right} AS r ON")
    keys = []
    for part in split_top(rest[9:], {"AND"})[0]:
        if len(part) != 7 or texts(part[:2]) != ["L", "."] or texts(part[3:6]) != ["=", "R", "."]:
            raise refuse("not l.a = r.b")
        keys.append({"left": unquote(part[2][1]), "right": unquote(part[6][1])})
    return {"kind": kind, "keys": keys, "bring": bring}


def extract_pivot(tokens: list[tuple[str, str]], context: dict[str, Any]) -> dict[str, Any]:
    names = {"SUM": "sum", "AVG": "avg", "MIN": "min", "MAX": "max", "COUNT": "count"}
    index: list[str] = []
    values: list[Any] = []
    column = value_column = agg = None
    for item in select_items(tokens):
        if len(item) == 1 and item[0][0] == "qid":
            index.append(unquote(item[0][1]))
            continue
        func, arg, _ = agg_call(item)
        words = texts(arg)
        if (
            func not in names
            or words[:2] != ["CASE", "WHEN"]
            or words[-1] != "END"
            or "THEN" not in words
        ):
            raise refuse("not FUNC(CASE WHEN ... END)")
        then = words.index("THEN")
        if arg[2][0] != "qid" or words[3] != "=" or arg[then + 1][0] != "qid":
            raise refuse("not WHEN col = value THEN col")
        column, value_column, agg = unquote(arg[2][1]), unquote(arg[then + 1][1]), names[func]
        values.append(sql_value(arg[4:then]))
    return {
        "index": index,
        "column": column,
        "values": values,
        "value_column": value_column,
        "agg": agg,
    }


# ---- the Python step types --------------------------------------------------------------------


def statements(tokens: list[tuple[str, str]]) -> list[str]:
    parts, _ = split_top(tokens, {";"})
    return [" ".join(texts(p)) for p in parts]


def py_literal(text: str) -> Any:
    try:
        value = (
            json.loads(text)
            if re.fullmatch(PY_STRING, text)
            else ast.literal_eval(text.replace(" ", ""))
        )
    except (ValueError, SyntaxError) as error:
        raise refuse("not a literal") from error
    if type(value) not in (int, float, str):
        raise refuse("not a number or text")
    return value


def extract_impute(tokens: list[tuple[str, str]], context: dict[str, Any]) -> dict[str, Any]:
    out = re.escape(context["output"])
    columns = []
    for stmt in statements(tokens)[1:]:
        m = re.fullmatch(rf"{out} \[ ({PY_STRING}) \] = {out} \[ \1 \] \. fillna \( (.*) \)", stmt)
        if m is None:
            raise refuse("not out[c] = out[c].fillna(...)")
        name, fill = json.loads(m.group(1)), m.group(2)
        stat = re.fullmatch(rf"{out} \[ {re.escape(m.group(1))} \] \. (mean|median) \( \)", fill)
        if stat:
            columns.append({"column": name, "strategy": stat.group(1)})
        elif re.fullmatch(rf"{out} \[ {re.escape(m.group(1))} \] \. mode \( \) \[ 0 \]", fill):
            columns.append({"column": name, "strategy": "mode"})
        else:
            columns.append({"column": name, "strategy": "constant", "value": py_literal(fill)})
    return {"columns": columns}


def extract_train(tokens: list[tuple[str, str]], context: dict[str, Any]) -> dict[str, Any]:
    stmts = statements(tokens)
    if len(stmts) != 7:
        raise refuse("not seven statements")
    imports = {re.fullmatch(r"from ([\w .]+) import (\w+)", s) for s in stmts[:2]}
    model_import = [m for m in imports if m and m.group(2) != "train_test_split"]
    x = re.fullmatch(rf"X = {context['input']} \[ \[ (.*) \] \]", stmts[2])
    y = re.fullmatch(rf"y = {context['input']} \[ ({PY_STRING}) \]", stmts[3])
    split = re.fullmatch(r".*test_size = ([\d.e+-]+) , random_state = (-?\d+) \)", stmts[4])
    model = re.fullmatch(r"model = (\w+) \( (.*) \)|model = (\w+) \( \)", stmts[5])
    if not (len(model_import) == 1 and x and y and split and model):
        raise refuse("statements do not have the generated shape")
    classes = {
        "LinearRegression": "linear_regression",
        "LogisticRegression": "logistic_regression",
        "RandomForestClassifier": "random_forest_classifier",
    }
    hyper: dict[str, Any] = {}
    for arg in (model.group(2) or "").split(" , "):
        pair = re.fullmatch(r"(\w+) = (.+)", arg)
        if pair and pair.group(1) != "random_state":
            hyper[pair.group(1)] = py_literal(pair.group(2))
    return {
        "model": classes.get(model_import[0].group(2), "?"),
        "features": [json.loads(s) for s in re.findall(PY_STRING, x.group(1))],
        "target": json.loads(y.group(1)),
        "test_size": float(split.group(1)),
        "seed": int(split.group(2)),
        "hyperparams": hyper,
    }


EXTRACTORS = {
    "rows.filter": extract_filter,
    "reshape.group": extract_group,
    "combine.join": extract_join,
    "reshape.pivot": extract_pivot,
    "ml.impute": extract_impute,
    "ml.train": extract_train,
}
PYTHON_TYPES = {"ml.impute", "ml.train"}


def match(step_type: str, code: str, context: dict[str, Any]) -> dict[str, Any]:
    tokenizer = py_tokens if step_type in PYTHON_TYPES else sql_tokens
    tokens = tokenizer(code)
    try:
        params = EXTRACTORS[step_type](tokens, context)
        again = tokenizer(generate(step_type, params, context))
    except (KeyError, TypeError, ValueError, IndexError, AttributeError) as error:
        raise refuse(f"extraction: {type(error).__name__}") from error
    if again != tokens:
        raise refuse("the code is not what the parameters generate")
    return params


__all__ = ["NoMatch", "match"]
