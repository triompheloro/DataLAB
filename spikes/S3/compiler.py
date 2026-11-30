# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: C901, E501, S608
# Justification: E501 - generated-SQL f-strings and prose stay on one line; C901 - a throwaway
# compiler whose dispatch reads best as a few long functions; S608 - the SQL is built from the
# specification's own identifiers and escaped literals (`lit`, `ident`), never from query data.
# The file is not shipped (spike S3, WP-S3).
"""Throwaway compiler of the Excel-like language to DuckDB SQL (spike S3).

Two entry points: `compile_rows` (calculated column or filter, evaluated per row) and
`compile_query` (a semantic query with measures, filter modification and periods).

Design of a measure query, the core of the spike:
- every dataset is read through a *secured scan* `s_<Dataset>` that applies the row-level
  security rules; nothing else ever names a raw table (`raw_<Dataset>`);
- the query has a `spine` of groups (the distinct values of the group-by columns, under the
  visual filters);
- each distinct filter context reached by `CALCULATE` becomes one CTE that aggregates the fact
  table under that context, keyed by the group columns the context keeps; the final select
  joins the contexts back to the spine and evaluates the scalar expression over their columns;
- period modifiers add a chain of CTEs that compute, per spine group, the set of dates of the
  shifted period, and the context CTE joins the fact rows on that date set.
"""

from dataclasses import dataclass, field

import schema
from exprparse import CompileError, Node, parse, walk
from scalar import (
    NULL,
    Val,
    binary,
    call,
    compare,
    cond,
    ident,
    lit,
    to_num,
    to_text,
    unit_interval,
)

AGGREGATES = {
    "SUM", "AVERAGE", "MIN", "MAX", "COUNT", "COUNTA", "COUNTBLANK", "COUNTROWS", "DISTINCTCOUNT",
    "MEDIAN", "PRODUCT", "STDEV", "STDEVP", "VAR", "VARP", "PERCENTILE", "SUMIF", "SUMIFS",
    "COUNTIF", "COUNTIFS", "AVERAGEIF", "AVERAGEIFS", "MINIFS", "MAXIFS", "WEIGHTEDAVERAGE",
}  # fmt: skip
REMOVERS = {"ALL", "REMOVEFILTERS", "ALLEXCEPT"}
PERIODS = {
    "PREVIOUSPERIOD",
    "SAMEPERIODLASTYEAR",
    "PARALLELPERIOD",
    "DATESBETWEEN",
    "YTD",
    "QTD",
    "MTD",
}
COUNT_LIKE = {"COUNT", "COUNTA", "COUNTBLANK", "COUNTROWS", "DISTINCTCOUNT", "COUNTIF", "COUNTIFS"}
MAX_CALCULATE_DEPTH = 8
GRAIN = {
    "Date": "day",
    "YearMonth": "month",
    "Month": "month",
    "Quarter": "quarter",
    "Year": "year",
}
GRAIN_ORDER = ["day", "month", "quarter", "year"]


class MissingAttributeError(Exception):
    """A rule uses a user attribute the user does not have: the rule grants nothing."""


@dataclass
class Security:
    """The security context and the rules of the model (query-engine.md, "Security rewriter")."""

    groups: frozenset[str] = frozenset()
    attributes: dict[str, str] = field(default_factory=dict)
    email: str = ""
    # dataset -> list of (principal groups, rule text); a rule applies to a user in any of its groups
    rules: dict[str, list[tuple[frozenset[str], str]]] = field(default_factory=dict)


@dataclass(frozen=True)
class Ctx:
    """A filter context: filters (column set, predicate), bound group columns, date-set period."""

    filters: tuple = ()  # type: ignore[type-arg]
    groups: frozenset[str] = frozenset()
    period: tuple | None = None  # type: ignore[type-arg]  # (calendar filters, groups, transforms)


@dataclass
class Registry:
    """The contexts a query reaches and the aggregates computed in each."""

    entries: dict = field(default_factory=dict)  # type: ignore[type-arg]  # (ctx, base) -> info
    group_by: list[str] = field(default_factory=list)

    def add(self, ctx: Ctx, base: str, sql: str, used: set[str], count_like: bool) -> str:
        info = self.entries.setdefault(
            (ctx, base), {"id": len(self.entries), "aggs": {}, "used": set()}
        )
        info["used"] |= used
        name = info["aggs"].setdefault(sql, f"a{len(info['aggs'])}")
        ref = f"c{info['id']}.{name}"
        return f"COALESCE({ref}, 0)" if count_like else ref


@dataclass
class State:
    """What an expression is compiled against."""

    mode: str  # "row" or "agg"
    owner: str | None = None  # row mode: the dataset whose row it is
    used: set[str] = field(default_factory=set)
    ctx: Ctx = field(default_factory=Ctx)
    reg: Registry | None = None
    depth: int = 0
    stack: tuple[str, ...] = ()
    allow_user: bool = True


def colkey(dataset: str, column: str) -> str:
    return f"{dataset}.{column}"


def columns_in(node: Node) -> set[str]:
    return {colkey(n[1], n[2]) for n in walk(node) if n[0] == "col" and n[1]}


def datasets_of(cols: set[str]) -> set[str]:
    return {c.split(".", 1)[0] for c in cols}


class Compiler:
    def __init__(self, security: Security) -> None:
        self.sec = security

    # ------------------------------------------------------------------ scans and security
    def secured_scans(self) -> str:
        scans = []
        for ds in schema.COLUMNS:
            rules = [
                rule for principals, rule in self.sec.rules.get(ds, []) if self._applies(principals)
            ]
            if ds in self.sec.rules and not rules:
                where = "FALSE"
            elif rules:
                parts = []
                for rule in rules:
                    st = State("row", owner=ds)
                    try:
                        parts.append(cond(self.expr(parse(rule), st)))
                    except MissingAttributeError:
                        parts.append(
                            "FALSE"
                        )  # deny by default: an unknown attribute matches nothing
                where = " OR ".join(parts)
            else:
                where = ""
            scans.append(
                f"s_{ds} AS (SELECT * FROM raw_{ds} AS {ident(ds)}{' WHERE ' + where if where else ''})"
            )
        return ",\n".join(scans)

    def _applies(self, principals: frozenset[str]) -> bool:
        return "*" in principals or bool(principals & self.sec.groups)

    def secured_dims(self) -> list[str]:
        return [ds for ds in schema.RELATIONSHIPS if ds in self.sec.rules]

    def dim_joins(self, used: set[str]) -> str:
        """Joins from the fact scan to the dimensions the query touches and every secured one.

        A secured dimension is joined inside: a left join would keep the fact rows whose
        dimension row the security rule removed (reported in S3.md, "Specification gaps").
        """
        text = ""
        for ds, (fcol, dcol) in schema.RELATIONSHIPS.items():
            secured = ds in self.sec.rules
            if ds in used or secured:
                kind = "JOIN" if secured else "LEFT JOIN"
                text += f" {kind} s_{ds} AS {ident(ds)} ON {ident(schema.FACT)}.{ident(fcol)} = {ident(ds)}.{ident(dcol)}"
        return text

    def from_clause(self, base: str, used: set[str]) -> str:
        text = f"s_{base} AS {ident(base)}"
        return text + (self.dim_joins(used) if base == schema.FACT else "")

    # ------------------------------------------------------------------ expressions
    def expr(self, node: Node, st: State) -> Val:
        kind = node[0]
        if kind == "num":
            value = node[1]
            if isinstance(value, int):
                return Val(str(value), "int", True)
            return Val(f"CAST({value!r} AS DOUBLE)", "num", True)
        if kind == "str":
            return Val(lit(node[1]), "text", True)
        if kind == "bool":
            return Val("TRUE" if node[1] else "FALSE", "bool", True)
        if kind == "empty":
            return NULL
        if kind == "pct":
            return binary("/", self.expr(node[1], st), Val("100", "int", True))
        if kind == "neg":
            return binary("-", Val("0", "int", True), self.expr(node[1], st))
        if kind == "bin":
            return binary(node[1], self.expr(node[2], st), self.expr(node[3], st))
        if kind == "col":
            return self.reference(node, st)
        if kind == "name":
            raise CompileError("E_NAME", f"{node[1]} is not a value here")
        return self.function(node, st)

    def column(self, dataset: str, name: str, st: State) -> Val:
        if dataset not in schema.COLUMNS or name not in schema.COLUMNS[dataset]:
            raise CompileError("E_NAME", f"unknown column {dataset}[{name}]")
        if st.mode == "row" and st.owner is not None and dataset != st.owner:
            if st.owner != schema.FACT or dataset not in schema.RELATIONSHIPS:
                raise CompileError(
                    "E_RELATED",
                    f"{dataset} cannot be reached from {st.owner} (RELATED goes many to one)",
                )
        st.used.add(dataset)
        return Val(f"{ident(dataset)}.{ident(name)}", schema.COLUMNS[dataset][name])

    def reference(self, node: Node, st: State) -> Val:
        _, dataset, name = node
        if dataset is not None:
            if st.mode == "agg":
                raise CompileError(
                    "E_CONTEXT", f"{dataset}[{name}] is not allowed outside an aggregation function"
                )
            return self.column(dataset, name, st)
        is_measure = name in schema.MEASURES
        is_column = st.owner is not None and name in schema.COLUMNS[st.owner]
        if is_measure and is_column:
            raise CompileError(
                "E_AMBIGUOUS", f"[{name}] is both a column and a measure: qualify it"
            )
        if is_measure:
            if st.mode == "row":
                raise CompileError(
                    "E_MEASURE_IN_ROW", f"a row expression cannot call the measure [{name}]"
                )
            return self.measure(name, st)
        if is_column and st.owner is not None:
            return self.column(st.owner, name, st)
        raise CompileError("E_NAME", f"unknown name [{name}]")

    def measure(self, name: str, st: State) -> Val:
        if name in st.stack:
            raise CompileError("E_CYCLE", "circular reference: " + " -> ".join((*st.stack, name)))
        inner = State("agg", ctx=st.ctx, reg=st.reg, depth=st.depth, stack=(*st.stack, name))
        return self.expr(parse(schema.MEASURES[name]), inner)

    def function(self, node: Node, st: State) -> Val:
        _, name, args = node
        if name in AGGREGATES:
            if st.mode == "row":
                raise CompileError(
                    "E_CONTEXT", f"{name} is an aggregation: not allowed in a row expression"
                )
            return self.aggregate(name, args, st)
        if name == "CALCULATE":
            if st.mode == "row":
                raise CompileError("E_CONTEXT", "CALCULATE is not allowed in a row expression")
            return self.calculate(args, st)
        if name in REMOVERS | PERIODS | {"KEEPFILTERS"}:
            raise CompileError("E_CONTEXT", f"{name} is only a CALCULATE modifier")
        if name == "RELATED":
            if len(args) != 1 or args[0][0] != "col" or args[0][1] is None:
                raise CompileError("E_ARGUMENT", "RELATED takes Dataset[Column]")
            return self.column(args[0][1], args[0][2], st)
        if name == "USEREMAIL":
            return Val(lit(self.sec.email), "text", True)
        if name == "USERATTRIBUTE":
            key = self.expr(args[0], st).sql
            for k, v in self.sec.attributes.items():
                if lit(k) == key:
                    return Val(lit(v), "text", True)
            raise MissingAttributeError(key)
        if name == "USERINGROUP":
            key = self.expr(args[0], st).sql
            return Val(
                "TRUE" if any(lit(g) == key for g in self.sec.groups) else "FALSE", "bool", True
            )
        return call(name, [self.expr(arg, st) for arg in args])

    # ------------------------------------------------------------------ aggregation
    def aggregate(self, name: str, args: tuple, st: State) -> Val:  # type: ignore[type-arg]
        if st.reg is None:
            raise CompileError("E_CONTEXT", "an aggregation needs a query context")
        if name in ("MIN", "MAX") and len(args) > 1:
            return call(name, [self.expr(arg, st) for arg in args])
        if name == "COUNTROWS":
            base = schema.FACT
            if args:
                if args[0][0] != "name" or args[0][1] not in schema.COLUMNS:
                    raise CompileError("E_ARGUMENT", "COUNTROWS takes a dataset")
                base = args[0][1]
            return self.register(name, base, "COUNT(*)", set(), st, True)
        row_nodes = list(args)
        inner = State("row")
        cols: set[str] = set()
        for arg in row_nodes:
            if any(
                n[0] == "col" and n[1] is None and n[2] not in schema.MEASURES for n in walk(arg)
            ):
                raise CompileError(
                    "E_CONTEXT",
                    f"an unqualified column in {name}() has no owning dataset: qualify it",
                )
            cols |= columns_in(arg)
            if any(
                n[0] == "call" and (n[1] in AGGREGATES or n[1] == "CALCULATE") for n in walk(arg)
            ):
                raise CompileError("E_NESTED_AGGREGATE", f"{name} cannot contain an aggregation")
        if not cols:
            raise CompileError("E_ARGUMENT", f"{name} needs a column")
        datasets = datasets_of(cols)
        base = (
            schema.FACT
            if schema.FACT in datasets
            else (next(iter(datasets)) if len(datasets) == 1 else "")
        )
        if not base:
            raise CompileError(
                "E_RELATED", "an aggregation over several dimensions needs a fact column"
            )
        inner.owner = base
        inner.mode = "row"
        return self.aggregate_sql(name, args, base, inner, st)

    def aggregate_sql(self, name: str, args: tuple, base: str, inner: State, st: State) -> Val:  # type: ignore[type-arg]
        def arg(i: int) -> Val:
            return self.expr(args[i], inner)

        def crits(first: int) -> str:
            parts = []
            for i in range(first, len(args), 2):
                parts.append(self.criterion(arg(i), args[i + 1], inner))
            return " AND ".join(parts)

        simple = {
            "SUM": "SUM({0})", "AVERAGE": "AVG({0})", "MIN": "MIN({0})", "MAX": "MAX({0})",
            "COUNT": "COUNT({0})", "COUNTA": "COUNT({0})", "DISTINCTCOUNT": "COUNT(DISTINCT {0})",
            "MEDIAN": "median({0})", "PRODUCT": "product({0})", "STDEV": "stddev_samp({0})",
            "STDEVP": "stddev_pop({0})", "VAR": "var_samp({0})", "VARP": "var_pop({0})",
        }  # fmt: skip
        if name in simple:
            if name in ("SUM", "AVERAGE", "MEDIAN", "PRODUCT", "STDEV", "STDEVP", "VAR", "VARP"):
                values = [
                    to_num(arg(i)) if arg(i).typ != "text" else arg(i) for i in range(len(args))
                ]
                if name == "SUM" and len(args) > 1:
                    parts = [f"SUM({v.sql})" for v in values]
                    return self.register(
                        name, base, " + ".join(parts), inner.used, st, False, raw=True
                    )
                value = arg(0)
                sql = simple[name].format(self._num_arg(value))
            elif name == "COUNT":
                value = arg(0)
                sql = (
                    f"COUNT({value.sql})"
                    if value.typ in ("int", "num", "date")
                    else "CAST(0 AS BIGINT)"
                )
            else:
                sql = simple[name].format(arg(0).sql)
            return self.register(name, base, sql, inner.used, st, name in COUNT_LIKE)
        if name == "COUNTBLANK":
            return self.register(
                name, base, f"(COUNT(*) - COUNT({arg(0).sql}))", inner.used, st, True
            )
        if name == "PERCENTILE":
            return self.register(
                name,
                base,
                f"quantile_cont({self._num_arg(arg(0))}, {self._num_arg(arg(1))})",
                inner.used,
                st,
                False,
            )
        if name == "WEIGHTEDAVERAGE":
            return self.register(
                name, base, f"(SUM({self._num_arg(arg(0))} * {self._num_arg(arg(1))}) / NULLIF(SUM({self._num_arg(arg(1))}), 0))",
                inner.used, st, False,
            )  # fmt: skip
        if name in ("SUMIF", "COUNTIF", "AVERAGEIF"):
            test = self.criterion(arg(0), args[1], inner)
            target = arg(2) if len(args) > 2 else arg(0)
            body = {"SUMIF": f"SUM({self._num_arg(target)}) FILTER (WHERE {test})",
                    "COUNTIF": f"COUNT(*) FILTER (WHERE {test})",
                    "AVERAGEIF": f"AVG({self._num_arg(target)}) FILTER (WHERE {test})"}[name]  # fmt: skip
            return self.register(name, base, body, inner.used, st, name == "COUNTIF")
        if name in ("COUNTIFS", "SUMIFS", "AVERAGEIFS", "MINIFS", "MAXIFS"):
            if name == "COUNTIFS":
                return self.register(
                    name, base, f"COUNT(*) FILTER (WHERE {crits(0)})", inner.used, st, True
                )
            fn = {"SUMIFS": "SUM", "AVERAGEIFS": "AVG", "MINIFS": "MIN", "MAXIFS": "MAX"}[name]
            return self.register(
                name,
                base,
                f"{fn}({self._num_arg(arg(0))}) FILTER (WHERE {crits(1)})",
                inner.used,
                st,
                False,
            )
        raise CompileError("E_NAME", f"unknown aggregation {name}")

    @staticmethod
    def _num_arg(value: Val) -> str:
        if value.typ in ("int", "num", "date", "null"):
            return value.sql
        if value.typ == "text":
            return f"TRY_CAST({value.sql} AS DOUBLE)"
        return to_num(value).sql

    def criterion(self, target: Val, node: Node, inner: State) -> str:
        """SUMIFS-style criterion (expression-language.md, "Conditional aggregation")."""
        crit = self.expr(node, inner)
        if node[0] != "str":
            return compare("=", target, crit).sql
        text = node[1]
        op = "="
        for candidate in ("<>", ">=", "<=", ">", "<", "="):
            if text.startswith(candidate):
                op, text = candidate, text[len(candidate) :]
                break
        try:
            number = float(text)
            return f"({target.sql} {'<>' if op == '<>' else op} {number!r})"
        except ValueError:
            pass
        if op in ("=", "<>") and any(ch in text for ch in "*?"):
            pattern = (
                text.replace("\\", "\\\\")
                .replace("%", "\\%")
                .replace("_", "\\_")
                .replace("*", "%")
                .replace("?", "_")
            )
            like = f"{target.sql} ILIKE {lit(pattern)} ESCAPE '\\'"
            return f"COALESCE({like}, FALSE)" if op == "=" else f"(NOT COALESCE({like}, FALSE))"
        return compare(op, target, Val(lit(text), "text", True)).sql

    def register(
        self,
        name: str,
        base: str,
        sql: str,
        used: set[str],
        st: State,
        count_like: bool,
        raw: bool = False,
    ) -> Val:
        if st.reg is None:
            raise CompileError("E_CONTEXT", "an aggregation needs a query context")
        ref = st.reg.add(st.ctx, base, sql, set(used) | {base}, count_like)
        return Val(ref, "int" if count_like else "num")

    # ------------------------------------------------------------------ CALCULATE
    def calculate(self, args: tuple, st: State) -> Val:  # type: ignore[type-arg]
        if not args:
            raise CompileError("E_ARITY", "CALCULATE needs an expression")
        if st.depth + 1 > MAX_CALCULATE_DEPTH:
            raise CompileError(
                "E_DEPTH", f"CALCULATE nested more than {MAX_CALCULATE_DEPTH} levels"
            )
        ctx = st.ctx
        mods = args[1:]
        for mod in mods:
            if mod[0] == "call" and mod[1] in REMOVERS:
                ctx = self.remove(ctx, mod)
        for mod in mods:
            if mod[0] == "call" and mod[1] in REMOVERS:
                continue
            ctx = self.add(ctx, mod, st)
        inner = State("agg", ctx=ctx, reg=st.reg, depth=st.depth + 1, stack=st.stack)
        return self.expr(args[0], inner)

    def remove(self, ctx: Ctx, mod: Node) -> Ctx:
        name, args = mod[1], mod[2]
        if name == "ALL":
            if args:
                raise CompileError("E_ARITY", "ALL() takes no argument")
            return Ctx()
        if name == "REMOVEFILTERS":
            if not args:
                raise CompileError("E_ARITY", "REMOVEFILTERS needs a column or a dataset")
            doomed: set[str] = set()
            for arg in args:
                if arg[0] == "col" and arg[1] in schema.COLUMNS:
                    doomed.add(colkey(arg[1], arg[2]))
                elif arg[0] == "name" and arg[1] in schema.COLUMNS:
                    doomed |= {colkey(arg[1], c) for c in schema.COLUMNS[arg[1]]}
                else:
                    raise CompileError("E_ARGUMENT", "REMOVEFILTERS takes columns or a dataset")
            return self.strip(ctx, doomed)
        # ALLEXCEPT
        if not args or args[0][0] != "name" or args[0][1] not in schema.COLUMNS:
            raise CompileError("E_ARGUMENT", "ALLEXCEPT takes a dataset first")
        dataset = args[0][1]
        keep = {colkey(a[1], a[2]) for a in args[1:] if a[0] == "col"}
        if any(a[0] != "col" or a[1] != dataset for a in args[1:]):
            raise CompileError("E_ARGUMENT", "ALLEXCEPT columns must belong to the dataset")
        return self.strip(ctx, {colkey(dataset, c) for c in schema.COLUMNS[dataset]} - keep)

    def strip(self, ctx: Ctx, doomed: set[str]) -> Ctx:
        filters = tuple(f for f in ctx.filters if not (f[0] & doomed))
        period = ctx.period
        if period and any(c.startswith(schema.DATE_TABLE + ".") for c in doomed):
            period = None
        return Ctx(filters, ctx.groups - doomed, period)

    def add(self, ctx: Ctx, mod: Node, st: State) -> Ctx:
        if mod[0] == "call" and mod[1] in PERIODS:
            return self.period(ctx, mod, st)
        keep = False
        if mod[0] == "call" and mod[1] == "KEEPFILTERS":
            if len(mod[2]) != 1:
                raise CompileError("E_ARITY", "KEEPFILTERS takes one condition")
            mod, keep = mod[2][0], True
        for n in walk(mod):
            if n[0] == "call" and (n[1] in AGGREGATES or n[1] == "CALCULATE"):
                raise CompileError(
                    "E_MEASURE_IN_ROW",
                    "a filter modifier is a row expression: no implicit row-to-filter conversion",
                )
            if n[0] == "col" and n[1] is None and n[2] in schema.MEASURES:
                raise CompileError(
                    "E_MEASURE_IN_ROW", f"a row expression cannot call the measure [{n[2]}]"
                )
            if n[0] == "col" and n[1] is None:
                raise CompileError("E_AMBIGUOUS", f"[{n[2]}] in a modifier must be qualified")
        for conjunct in self.conjuncts(mod):
            cols = columns_in(conjunct)
            if not cols:
                raise CompileError("E_ARGUMENT", "a filter modifier must mention a column")
            if not keep:
                ctx = self.strip(ctx, cols)
            ctx = Ctx((*ctx.filters, (frozenset(cols), conjunct)), ctx.groups, ctx.period)
        return ctx

    def conjuncts(self, node: Node) -> list[Node]:
        if node[0] == "call" and node[1] == "AND":
            return [c for arg in node[2] for c in self.conjuncts(arg)]
        return [node]

    def period(self, ctx: Ctx, mod: Node, st: State) -> Ctx:
        name, args = mod[1], mod[2]
        if name in ("SAMEPERIODLASTYEAR", "QTD", "MTD") and args:
            raise CompileError("E_ARITY", f"{name}() takes no argument")
        if name == "YTD" and args:
            raise CompileError("E_UNSUPPORTED", "YTD(year_end) is not compiled by the spike")
        cal = schema.DATE_TABLE + "."
        frozen_filters = tuple(f for f in ctx.filters if all(c.startswith(cal) for c in f[0]))
        frozen_groups = frozenset(g for g in ctx.groups if g.startswith(cal))
        if name == "SAMEPERIODLASTYEAR":
            step: tuple = ("shift", -1, "year")  # type: ignore[type-arg]
        elif name == "PARALLELPERIOD":
            if (
                len(args) != 2
                or args[1][0] != "str"
                or not isinstance(self.const(args[0], st), (int, float))
            ):
                raise CompileError(
                    "E_ARGUMENT", "PARALLELPERIOD(n, unit) takes a number and a unit text"
                )
            step = ("parallel", self.const(args[0], st), args[1][1].lower())
        elif name == "PREVIOUSPERIOD":
            n = self.const(args[0], st) if args else 1
            grains = [
                GRAIN[g.split(".", 1)[1]]
                for g in (frozen_groups | (ctx.period[1] if ctx.period else frozenset()))
                if g.split(".", 1)[1] in GRAIN
            ]
            if not grains:
                raise CompileError(
                    "E_PERIOD_GRAIN",
                    "PREVIOUSPERIOD needs the query to group by a date column to know the period",
                )
            step = ("prev", n, min(grains, key=GRAIN_ORDER.index))
        elif name in ("YTD", "QTD", "MTD"):
            step = ("todate", {"YTD": "year", "QTD": "quarter", "MTD": "month"}[name])
        else:  # DATESBETWEEN
            if len(args) != 2:
                raise CompileError("E_ARITY", "DATESBETWEEN takes a start and an end")
            bounds = []
            for arg in args:
                if columns_in(arg):
                    raise CompileError("E_ARGUMENT", "DATESBETWEEN takes constant dates")
                bounds.append(self.expr(arg, State("row")).sql)
            step = ("between", bounds[0], bounds[1])
        remaining = tuple(f for f in ctx.filters if f not in frozen_filters)
        remaining_groups = frozenset(g for g in ctx.groups if g not in frozen_groups)
        if ctx.period:
            period = (ctx.period[0], ctx.period[1], (*ctx.period[2], step))
        else:
            period = (frozen_filters, frozen_groups, (step,))
        return Ctx(remaining, remaining_groups, period)

    def const(self, node: Node, st: State) -> float | int:
        if node[0] == "num":
            return node[1]
        if node[0] == "neg" and node[1][0] == "num":
            return -node[1][1]
        raise CompileError("E_ARGUMENT", "a number constant is expected")

    # ------------------------------------------------------------------ query assembly
    def predicate(self, conjunct: Node, used: set[str]) -> str:
        st = State("row", owner=schema.FACT, used=used)
        return cond(self.expr(conjunct, st))

    def build(
        self, group_by: list[str], filters: list[str], measures: list[tuple[str, str]]
    ) -> str:
        reg = Registry(group_by=group_by)
        vis_filters = []
        for text in filters:
            for conjunct in self.conjuncts(parse(text)):
                for n in walk(conjunct):
                    if n[0] == "col" and n[1] is None:
                        raise CompileError(
                            "E_AMBIGUOUS", "a visual filter must qualify its columns"
                        )
                vis_filters.append((frozenset(columns_in(conjunct)), conjunct))
        for g in group_by:
            ds, col = g.split(".", 1)
            if ds not in schema.COLUMNS or col not in schema.COLUMNS[ds]:
                raise CompileError("E_NAME", f"unknown group column {g}")
        ctx0 = Ctx(tuple(vis_filters), frozenset(group_by))
        selects = []
        for alias, text in measures:
            st = State("agg", ctx=ctx0, reg=reg)
            val = self.expr(parse(text), st)
            selects.append(f"{val.sql} AS {ident(alias)}")
        ctes = [self.secured_scans()]
        ctes.append(self.spine(group_by, vis_filters))
        joins = []
        for (ctx, base), info in sorted(reg.entries.items(), key=lambda kv: kv[1]["id"]):
            text, key_cols = self.context_cte(ctx, base, info, group_by)
            ctes.append(text)
            cid = f"c{info['id']}"
            on = (
                " AND ".join(f"sp.g{i} IS NOT DISTINCT FROM {cid}.g{i}" for i in key_cols) or "TRUE"
            )
            joins.append(f"LEFT JOIN {cid} ON {on}")
        keys = ", ".join(f"sp.g{i} AS {ident(g)}" for i, g in enumerate(group_by))
        head = (keys + ", ") if keys else ""
        return (
            "WITH "
            + ",\n".join(ctes)
            + f"\nSELECT {head}{', '.join(selects)}\nFROM spine sp "
            + " ".join(joins)
        )

    def spine(self, group_by: list[str], vis_filters: list) -> str:  # type: ignore[type-arg]
        if not group_by:
            return "spine AS (SELECT 1 AS one)"
        used: set[str] = set()
        cols = []
        for i, g in enumerate(group_by):
            ds, col = g.split(".", 1)
            used.add(ds)
            cols.append(f"{ident(ds)}.{ident(col)} AS g{i}")
        where = " AND ".join(self.predicate(f[1], used) for f in vis_filters)
        return f"spine AS (SELECT DISTINCT {', '.join(cols)} FROM {self.from_clause(schema.FACT, used)}{' WHERE ' + where if where else ''})"

    def context_cte(
        self, ctx: Ctx, base: str, info: dict, group_by: list[str]
    ) -> tuple[str, list[int]]:  # type: ignore[type-arg]
        cid = f"c{info['id']}"
        used = set(info["used"])
        aggs = ", ".join(f"{sql} AS {name}" for sql, name in info["aggs"].items())
        if ctx.period:
            return self.period_cte(ctx, base, cid, used, aggs, group_by)
        kept = [
            i
            for i, g in enumerate(group_by)
            if g in ctx.groups and (base == schema.FACT or g.startswith(base + "."))
        ]
        filters = [
            f
            for f in ctx.filters
            if base == schema.FACT or all(c.startswith(base + ".") for c in f[0])
        ]
        select_keys = []
        for i in kept:
            ds, col = group_by[i].split(".", 1)
            used.add(ds)
            select_keys.append(f"{ident(ds)}.{ident(col)} AS g{i}")
        where = " AND ".join(self.predicate(f[1], used) for f in filters)
        from_sql = self.from_clause(base, used)
        group = " GROUP BY " + ", ".join(str(n + 1) for n in range(len(kept))) if kept else ""
        head = ", ".join([*select_keys, aggs])
        return (
            f"{cid} AS (SELECT {head} FROM {from_sql}{' WHERE ' + where if where else ''}{group})",
            kept,
        )

    def period_cte(
        self, ctx: Ctx, base: str, cid: str, used: set[str], aggs: str, group_by: list[str]
    ) -> tuple[str, list[int]]:
        if base != schema.FACT:
            raise CompileError(
                "E_UNSUPPORTED", "a period modifier over a dimension aggregate is not compiled"
            )
        if ctx.period is None:
            raise CompileError("E_UNSUPPORTED", "no period")
        cal_filters, cal_groups, steps = ctx.period
        gcols = ", ".join(f"sp.g{i}" for i in range(len(group_by))) or "sp.one"
        cal = ident(schema.DATE_TABLE)
        calcol = f"{cal}.{ident(schema.DATE_COLUMN)}"
        on = (
            " AND ".join(
                f"{cal}.{ident(g.split('.', 1)[1])} IS NOT DISTINCT FROM sp.g{group_by.index(g)}"
                for g in sorted(cal_groups)
                if g in group_by
            )
            or "TRUE"
        )
        cal_used = {schema.DATE_TABLE}
        where = " AND ".join(
            cond(self.expr(f[1], State("row", owner=schema.DATE_TABLE, used=cal_used)))
            for f in cal_filters
        )
        parts = [
            f"{cid}_d0 AS (SELECT {gcols}, {calcol} AS d FROM spine sp JOIN s_{schema.DATE_TABLE} AS {cal} ON {on}{' WHERE ' + where if where else ''})"
        ]
        previous = f"{cid}_d0"
        for k, step in enumerate(steps, start=1):
            name = f"{cid}_d{k}"
            parts.append(f"{name} AS ({self.date_step(step, previous, gcols, cal, calcol)})")
            previous = name
        bind = [i for i, g in enumerate(group_by) if g in ctx.groups]
        for i in bind:
            used.add(group_by[i].split(".", 1)[0])
        conds = [
            f"{ident(group_by[i].split('.', 1)[0])}.{ident(group_by[i].split('.', 1)[1])} IS NOT DISTINCT FROM sp.g{i}"
            for i in bind
        ]
        for f in ctx.filters:
            conds.append(self.predicate(f[1], used))
        fact = ident(schema.FACT)
        join_dn = (
            " AND ".join(
                f"{previous}.g{i} IS NOT DISTINCT FROM sp.g{i}" for i in range(len(group_by))
            )
            or "TRUE"
        )
        body = (
            f"{cid} AS (SELECT {gcols}, {aggs} FROM spine sp JOIN {previous} ON {join_dn} "
            f"JOIN s_{schema.FACT} AS {fact} ON {fact}.{ident(schema.FACT_DATE)} = {previous}.d{self.dim_joins(used)}"
            + (" WHERE " + " AND ".join(conds) if conds else "")
            + f" GROUP BY {gcols})"
        )
        parts.append(body)
        return ",\n".join(parts), list(range(len(group_by)))

    def date_step(self, step: tuple, previous: str, gcols: str, cal: str, calcol: str) -> str:  # type: ignore[type-arg]
        keys = ", ".join(f"p.g{i}" for i in range(gcols.count("sp.g"))) or "p.one"
        kind = step[0]
        if kind == "shift":
            return f"SELECT DISTINCT {keys}, CAST(p.d + {unit_interval(step[2], str(step[1]))} AS DATE) AS d FROM {previous} p"
        if kind == "prev":
            unit = step[2]
            shifted = (
                f"CAST(date_trunc('{unit}', p.d) + {unit_interval(unit, str(-step[1]))} AS DATE)"
            )
            return (
                f"SELECT {keys}, {cal}.{ident(schema.DATE_COLUMN)} AS d FROM "
                f"(SELECT DISTINCT {keys}, {shifted} AS pd FROM {previous} p) p "
                f"JOIN s_{schema.DATE_TABLE} AS {cal} ON CAST(date_trunc('{unit}', {calcol}) AS DATE) = p.pd"
            )
        if kind == "parallel":
            unit = step[2]
            shifted = (
                f"CAST(date_trunc('{unit}', p.d + {unit_interval(unit, str(step[1]))}) AS DATE)"
            )
            return (
                f"SELECT {keys}, {cal}.{ident(schema.DATE_COLUMN)} AS d FROM "
                f"(SELECT DISTINCT {keys}, {shifted} AS pd FROM {previous} p) p "
                f"JOIN s_{schema.DATE_TABLE} AS {cal} ON CAST(date_trunc('{unit}', {calcol}) AS DATE) = p.pd"
            )
        if kind == "todate":
            unit = step[1]
            return (
                f"SELECT {keys}, {calcol} AS d FROM (SELECT {keys}, max(p.d) AS m FROM {previous} p GROUP BY ALL) p "
                f"JOIN s_{schema.DATE_TABLE} AS {cal} ON {calcol} BETWEEN CAST(date_trunc('{unit}', p.m) AS DATE) AND p.m"
            )
        return (
            f"SELECT {keys}, {calcol} AS d FROM (SELECT DISTINCT {keys} FROM {previous} p) p "
            f"JOIN s_{schema.DATE_TABLE} AS {cal} ON {calcol} BETWEEN {step[1]} AND {step[2]}"
        )

    # ------------------------------------------------------------------ rows
    def rows(self, dataset: str, text: str, kind: str) -> str:
        if dataset not in schema.COLUMNS:
            raise CompileError("E_NAME", f"unknown dataset {dataset}")
        st = State("row", owner=dataset)
        val = self.expr(parse(text), st)
        key = f"{ident(dataset)}.{ident(schema.KEYS[dataset])}"
        scans = self.secured_scans()
        from_sql = self.from_clause(dataset, st.used)
        if kind == "filter":
            return f"WITH {scans}\nSELECT {key} AS k FROM {from_sql} WHERE {cond(val)} ORDER BY 1"
        return f"WITH {scans}\nSELECT {key} AS k, {val.sql} AS v FROM {from_sql} ORDER BY 1"


def compile_query(sec: Security, group_by: list[str], filters: list[str], expression: str) -> str:
    return Compiler(sec).build(group_by, filters, [("value", expression)])


def compile_rows(sec: Security, dataset: str, expression: str, kind: str = "column") -> str:
    return Compiler(sec).rows(dataset, expression, kind)


__all__ = ["CompileError", "Compiler", "Security", "compile_query", "compile_rows", "to_text"]
