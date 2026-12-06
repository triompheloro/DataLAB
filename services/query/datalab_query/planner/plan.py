# SPDX-License-Identifier: AGPL-3.0-or-later
"""The relational plan vocabulary (query-engine.md, "Query path"; WP-M2-01).

A plan is a tree of typed nodes; it is the only language between the callers and the executor.
The expression nodes are the minimum the executor needs for filters, projections and sorts: the
expression language of WP-M2-06 will replace them. Every literal is a value, never SQL text.
"""

import uuid
from typing import Annotated, Final
from typing import Literal as Kind

from datalab_common.query_context import QueryContext
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

MAX_WINDOW_ROWS: Final = 100_000
# The most nodes of one expression, and the most operands of one call: what a hostile expression
# can cost (the compiler of dl-expr keeps to the same numbers).
MAX_PLAN_NODES: Final = 20_000
MAX_CALL_ARGS: Final = 256
# A float must be finite: JSON has no infinity or NaN, so they would round-trip as null.
Value = bool | int | Annotated[float, Field(allow_inf_nan=False)] | str | None


class Node(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# --- Expressions ------------------------------------------------------------------------------


class Column(Node):
    kind: Kind["column"] = "column"
    name: str = Field(min_length=1, max_length=1000)


class Literal(Node):
    kind: Kind["literal"] = "literal"
    value: Value


class Compare(Node):
    kind: Kind["compare"] = "compare"
    op: Kind["eq", "ne", "lt", "le", "gt", "ge"]
    left: Expression
    right: Expression


class And(Node):
    kind: Kind["and"] = "and"
    operands: tuple[Expression, ...] = Field(min_length=1)


class Or(Node):
    kind: Kind["or"] = "or"
    operands: tuple[Expression, ...] = Field(min_length=1)


class Not(Node):
    kind: Kind["not"] = "not"
    operand: Expression


class IsNull(Node):
    kind: Kind["is_null"] = "is_null"
    operand: Expression


ValueType = Kind[
    "integer", "number", "decimal", "text", "boolean",
    "date", "datetime", "time", "duration", "empty",
]  # fmt: skip
# The operations of the expression language, each defined in planner/README.md.
CallOp = Kind[
    "add", "sub", "mul", "div", "pow", "neg", "pos",
    "eq", "ne", "lt", "le", "gt", "ge", "concat", "convert", "trunc_int", "numbervalue",
    "if", "ifs", "and", "or", "xor", "not", "iferror", "ifna", "coalesce", "na",
    "is_blank", "has_value", "is_error", "is_na", "is_even", "is_odd", "type_code",
    "abs", "sign", "sqrt", "exp", "ln", "log", "log10", "mod", "quotient", "divide", "int",
    "trunc", "round", "roundup", "rounddown", "mround", "ceiling", "floor", "even", "odd",
    "sin", "cos", "tan", "asin", "acos", "atan", "atan2", "degrees", "radians",
    "gcd", "lcm", "fact", "clamp",
    "user_email", "user_groups", "user_attribute", "user_in_group",
]  # fmt: skip


class Call(Node):
    """An operation of the expression language (WP-M2-06): `type` is the type of its result,
    `of` the type of its operands where the meaning depends on it (`"integer"`, or
    `"number,text"` for two operands of different types)."""

    kind: Kind["call"] = "call"
    op: CallOp
    type: ValueType
    of: str | None = Field(default=None, pattern=r"^[a-z]+(,[a-z]+)?$")
    args: tuple[Expression, ...] = Field(default=(), max_length=MAX_CALL_ARGS)


Expression = Annotated[
    Column | Literal | Compare | And | Or | Not | IsNull | Call, Field(discriminator="kind")
]


# --- Sources ----------------------------------------------------------------------------------


class ExtractSource(Node):
    """An extract version: the storage keys of its parts, resolved by the API service."""

    kind: Kind["extract"] = "extract"
    dataset_id: uuid.UUID
    version: int = Field(ge=1)
    files: tuple[str, ...] = Field(min_length=1, max_length=10_000)


class ConnectorSource(Node):
    """A connector's Arrow stream (WP-M2-04)."""

    kind: Kind["connector"] = "connector"
    stream_id: str = Field(min_length=1, max_length=200)


# --- Nodes ------------------------------------------------------------------------------------


class Scan(Node):
    node: Kind["scan"] = "scan"
    source: Annotated[ExtractSource | ConnectorSource, Field(discriminator="kind")]
    # None reads every column; the planner of WP-M2-13 decides, the executor does not hide it.
    columns: tuple[str, ...] | None = None


class Filter(Node):
    node: Kind["filter"] = "filter"
    input: PlanNode
    predicate: Expression


class ProjectItem(Node):
    expression: Expression
    alias: str = Field(min_length=1, max_length=1000)


class Project(Node):
    node: Kind["project"] = "project"
    input: PlanNode
    items: tuple[ProjectItem, ...] = Field(min_length=1)


class SortKey(Node):
    expression: Expression
    descending: bool = False
    nulls_last: bool = True


class Sort(Node):
    node: Kind["sort"] = "sort"
    input: PlanNode
    keys: tuple[SortKey, ...] = Field(min_length=1)


class Limit(Node):
    node: Kind["limit"] = "limit"
    input: PlanNode
    count: int = Field(ge=0)
    offset: int = Field(default=0, ge=0)


class Distinct(Node):
    node: Kind["distinct"] = "distinct"
    input: PlanNode


class Join(Node):
    node: Kind["join"] = "join"
    left: PlanNode
    right: PlanNode
    kind: Kind["inner", "left", "right", "full", "semi", "anti"]
    on: Expression


class Measure(Node):
    function: Kind["count", "sum", "min", "max", "avg"]
    argument: Expression | None = None
    alias: str = Field(min_length=1, max_length=1000)


class Aggregate(Node):
    node: Kind["aggregate"] = "aggregate"
    input: PlanNode
    group_by: tuple[Expression, ...] = ()
    measures: tuple[Measure, ...] = Field(min_length=1)


class Union(Node):
    node: Kind["union"] = "union"
    inputs: tuple[PlanNode, ...] = Field(min_length=2)
    distinct: bool = False


class Values(Node):
    node: Kind["values"] = "values"
    columns: tuple[str, ...] = Field(min_length=1)
    rows: tuple[tuple[Value, ...], ...]


class Materialise(Node):
    """The boundary that hands its input to a sandbox and continues from the returned file
    (Python code steps, WP-M2-09)."""

    node: Kind["materialise"] = "materialise"
    input: PlanNode
    purpose: str = Field(min_length=1, max_length=100)


AnyNode = (
    Scan
    | Filter
    | Project
    | Sort
    | Limit
    | Distinct
    | Join
    | Aggregate
    | Union
    | Values
    | Materialise
)
PlanNode = Annotated[AnyNode, Field(discriminator="node")]

_MODELS: tuple[type[Node], ...] = (
    Compare, And, Or, Not, IsNull, Call, Filter, Project, ProjectItem, SortKey, Sort, Limit,
    Distinct, Join, Measure, Aggregate, Union, Materialise,
)  # fmt: skip
for _model in _MODELS:
    _model.model_rebuild()

_PLAN = TypeAdapter(PlanNode)


def parse_plan(document: str | bytes) -> AnyNode:
    """Validate a JSON plan; anything outside the vocabulary raises `ValidationError`."""
    return _PLAN.validate_json(document)


# --- Request ----------------------------------------------------------------------------------


class Window(Node):
    """A window of rows by position: exactly `limit` rows after `offset` (fewer at the end)."""

    offset: int = Field(ge=0)
    limit: int = Field(ge=1, le=MAX_WINDOW_ROWS)


class QueryRequest(Node):
    """The internal call of the API service: the plan and who asks."""

    query_id: uuid.UUID
    context: QueryContext
    plan: PlanNode
    priority: Kind["interactive", "refresh", "export"] = "interactive"
    window: Window | None = None
    time_budget_seconds: float | None = Field(default=None, gt=0)
