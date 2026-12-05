# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: E501, C901
# Justification: E501 - token pools and keyword lists are data kept whole; C901 - mutate and run_fuzz are flat dispatches over a list of operators and techniques, throwaway code
# ruff: noqa: S311
# Justification: S311 - seeded pseudo-random mutations for a test; nothing here is a secret
"""Mutation fuzzing: an oracle that does not come from the corpus labels.

Generated code is mutated at token level (deletions, swaps, replacements, comments, case).
For the SQL step types every mutant a technique accepts is run on DuckDB, together with the code
generated from the accepted parameters; different rows or columns is a wrong acceptance, whatever
the corpus says. For the Python step types no code is run (user code runs only in a sandbox);
the report lists the mutants accepted by one technique and refused by another, for a human to
triage.
"""

import json
import random
import re
import sys
import warnings
from pathlib import Path
from typing import Any

import duckdb
from common import NoMatch, placeholder, substitute
from gen import CONTEXTS, generate
from paramgen import NAMES, parameter_sets
from techniques import TECHNIQUES
from validate import is_valid

PER_TYPE = 300
SQL_TYPES = ["rows.filter", "reshape.group", "combine.join", "reshape.pivot"]
LEX = re.compile(
    r"""'(?:[^']|'')*'|"(?:[^"]|"")*"|\{\w+\}|\d+\.?\d*(?:[eE][+-]?\d+)?|\w+|<>|>=|<=|!=|[^\s\w]"""
)
POOL = {
    "sql": ["AND", "OR", "NOT", "(", ")", "*", "1", "0", "NULL", "DISTINCT", "DESC", "LIMIT", "BY", "WHERE", ",", "=", "<", "+"],
    "python": ["not", "and", "(", ")", "[", "]", ",", "=", "0", "1", "None", "True", "**", "."],
}  # fmt: skip
KEYWORDS = {"SELECT", "FROM", "WHERE", "GROUP", "BY", "AND", "OR", "IN", "IS", "NULL", "NOT", "AS", "ON", "JOIN", "LEFT", "RIGHT", "FULL", "INNER", "CASE", "WHEN", "THEN", "END", "SUM", "AVG", "MIN", "MAX", "COUNT", "DISTINCT"}  # fmt: skip


def numeric(step_type: str, params: dict[str, Any], rng: random.Random) -> dict[str, Any]:
    """The same parameters with every value an integer 0..9, so that the fixture can answer."""
    text = json.dumps(params)

    def conv(node: Any, key: str = "") -> Any:
        if isinstance(node, dict):
            return {k: conv(v, k) for k, v in node.items()}
        if isinstance(node, list):
            return [conv(v, key) for v in node]
        if (
            key in ("value", "values")
            and isinstance(node, (int, float, str))
            and not isinstance(node, bool)
        ):
            return rng.randint(0, 9) if key == "value" else node
        return node

    out = conv(json.loads(text))
    if step_type == "reshape.pivot":
        out["values"] = rng.sample(range(10), rng.randint(1, 4))
    if step_type == "rows.filter":
        fix_in_lists(out["condition"], rng)
    return out


def fix_in_lists(node: dict[str, Any], rng: random.Random) -> None:
    for kids in (node.get("all"), node.get("any")):
        for kid in kids or []:
            fix_in_lists(kid, rng)
    if node.get("op") == "in":
        node["value"] = [rng.randint(0, 9) for _ in node["value"]]


def lex(code: str) -> list[tuple[int, int]]:
    return [m.span() for m in LEX.finditer(code)]


def mutate(code: str, language: str, rng: random.Random) -> str:
    spans = lex(code)
    pieces = [code[a:b] for a, b in spans]
    gaps = [code[spans[i][1] : spans[i + 1][0]] for i in range(len(spans) - 1)] + [""]
    head = code[: spans[0][0]]
    n = len(pieces)
    op = rng.choice(
        [
            "delete",
            "dup",
            "swap",
            "swap_adjacent",
            "replace",
            "pool",
            "insert",
            "number",
            "unquote",
            "case",
            "comment",
            "newline",
        ]
    )
    i, j = rng.randrange(n), rng.randrange(n)
    if op == "delete":
        del pieces[i], gaps[i]
    elif op == "dup":
        pieces.insert(i, pieces[i])
        gaps.insert(i, " ")
    elif op == "swap":
        pieces[i], pieces[j] = pieces[j], pieces[i]
    elif op == "swap_adjacent" and i + 1 < n:
        pieces[i], pieces[i + 1] = pieces[i + 1], pieces[i]
    elif op == "replace":
        pieces[i] = pieces[j]
    elif op == "pool":
        pieces[i] = rng.choice(POOL[language])
    elif op == "insert":
        pieces.insert(i, rng.choice(POOL[language]))
        gaps.insert(i, " ")
    elif op == "number":
        pieces[i] = re.sub(r"\d+", lambda m: str(int(m.group()) + 1), pieces[i], count=1)
    elif op == "unquote" and pieces[i].startswith('"') and language == "sql":
        pieces[i] = pieces[i][1:-1]
    elif op == "case":
        pieces[i] = pieces[i].lower() if pieces[i].upper() in KEYWORDS else pieces[i]
    elif op == "comment":
        gaps[i] = " -- c\n" if language == "sql" else "  # c\n"
    elif op == "newline":
        gaps[i] = "\n   " if language == "sql" else gaps[i]
    return head + "".join(p + g for p, g in zip(pieces, gaps, strict=False))


def mutants(step_type: str, language: str) -> list[tuple[dict[str, Any], str]]:
    rng = random.Random(f"S5/fuzz/{step_type}")
    out = []
    sets = parameter_sets(step_type, 100)
    for params in sets:
        p = numeric(step_type, params, rng) if step_type in SQL_TYPES else params
        if not is_valid(step_type, p):
            p = params
        code = generate(step_type, p)
        for _ in range(PER_TYPE // 100):
            mutated = code
            for _ in range(rng.choice([1, 1, 2])):
                mutated = mutate(mutated, language, rng)
            if mutated != code:
                out.append((p, mutated))
    return out


def fixture() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(":memory:")
    con.execute("SET threads TO 1")
    cols = ", ".join(f'"{n.replace(chr(34), chr(34) * 2)}" BIGINT' for n in NAMES)
    for name, rows in (("input", 150), ("orders", 90), ("customers", 40)):
        table = placeholder(name)
        con.execute(f"CREATE TABLE {table} ({cols})")
        for r in range(rows):
            vals = [
                None if (r * 3 + i * 7) % 13 == 0 else (r * 5 + i * 11) % 10
                for i in range(len(NAMES))
            ]
            con.execute(f"INSERT INTO {table} VALUES ({', '.join('?' * len(vals))})", vals)  # noqa: S608
    return con


def run(con: duckdb.DuckDBPyConnection, sql: str) -> Any:
    try:
        cur = con.execute(substitute(sql, ["input", "orders", "customers"]))
        return [d[0] for d in cur.description], sorted(cur.fetchall(), key=repr)
    except duckdb.Error as error:
        return ("error", type(error).__name__)


def verdict(
    con: duckdb.DuckDBPyConnection, step_type: str, code: str, params: dict[str, Any]
) -> str:
    edited = run(con, code)
    generated = run(con, generate(step_type, params))
    if edited[0] == "error" and generated[0] == "error":
        return "both_error"
    if edited[0] == "error":
        return "edit_does_not_run"
    if generated[0] == "error":
        return "generated_does_not_run"
    return "same" if edited == generated else "different"


def run_fuzz() -> dict[str, Any]:
    warnings.simplefilter("ignore", SyntaxWarning)  # mutants contain stray backslashes
    con = fixture()
    report: dict[str, Any] = {"per_type": PER_TYPE, "types": {}}
    for step_type in CONTEXTS:
        language = "sql" if step_type in SQL_TYPES else "python"
        cases = mutants(step_type, language)
        ctx = CONTEXTS[step_type]
        accepted: dict[str, dict[int, dict[str, Any]]] = {t: {} for t in TECHNIQUES}
        for k, (_, code) in enumerate(cases):
            for name, matcher in TECHNIQUES.items():
                try:
                    accepted[name][k] = matcher(step_type, code, ctx)
                except NoMatch:
                    pass
                except Exception as error:
                    accepted[name][k] = {"crash": f"{type(error).__name__}: {error}"}
        entry: dict[str, Any] = {"mutants": len(cases), "techniques": {}}
        for name in TECHNIQUES:
            counts: dict[str, int] = {"accepted": len(accepted[name]), "crash": 0}
            examples = []
            for k, params in accepted[name].items():
                if "crash" in params:
                    counts["crash"] += 1
                    continue
                if language == "sql":
                    v = verdict(con, step_type, cases[k][1], params)
                    counts[v] = counts.get(v, 0) + 1
                    if v in ("different", "edit_does_not_run"):
                        examples.append({"code": cases[k][1], "params": params, "verdict": v})
            entry["techniques"][name] = {"counts": counts, "wrong_examples": examples}
        names = list(TECHNIQUES)
        entry["ast_accepts_but_refused_by"] = {
            n: [cases[k][1] for k in accepted["ast"] if k not in accepted[n]]
            for n in names
            if n != "ast"
        }
        report["types"][step_type] = entry
    return report


def main() -> None:
    report = run_fuzz()
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "results/fuzz.jsonl")
    lines = [
        json.dumps({"step_type": t, **entry}, sort_keys=True, ensure_ascii=False)
        for t, entry in report["types"].items()
    ]
    path.write_text("\n".join(lines) + "\n")
    for step_type, entry in report["types"].items():
        print(step_type, entry["mutants"], {n: t["counts"] for n, t in entry["techniques"].items()})


if __name__ == "__main__":
    main()
