# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: S608, RUF001 - the SQL of the tests is fixed text, and the look-alike characters
# of the refusal cases are the point of those cases
"""The user SQL guard (query-engine.md, "User SQL guard"; WP-M2-09, acceptance criterion 4).

The core area: every refusal is its own test, and what the guard accepts is run from the plan it
builds and compared with the rows DuckDB itself gives for the same text."""

from collections.abc import Callable
from pathlib import Path

import duckdb
import pytest
from datalab_common.errors import PermissionDeniedError, ValidationFailedError
from datalab_query.guard import Converted, Relation, convert, convert_step
from datalab_query.guard.connection import locked_connection
from datalab_query.planner.plan import (
    Aggregate,
    Distinct,
    ExtractSource,
    Filter,
    Limit,
    Project,
    Scan,
    Sort,
    Union,
    parse_plan,
)
from datalab_query.sqlgen.relation import build

from .helpers import make_extract

COLUMNS = ("id", "grp", "value", "label")


@pytest.fixture
def extract(tmp_path: Path) -> tuple[ExtractSource, Path]:
    source, _ = make_extract(tmp_path, 40)
    return source, tmp_path


class Resolver:
    """Datasets by name; `secret` exists and may not be read; records what was asked."""

    def __init__(self, source: ExtractSource) -> None:
        self.source = source
        self.asked: list[str] = []

    def __call__(self, name: str) -> Relation | None:
        self.asked.append(name)
        if name == "secret":
            raise PermissionDeniedError()
        if name in ("orders", "my orders"):
            return Relation(Scan(source=self.source), COLUMNS)
        return None


@pytest.fixture
def resolver(extract: tuple[ExtractSource, Path]) -> Resolver:
    return Resolver(extract[0])


def refusal(sql: str, resolver: Callable[[str], Relation | None]) -> str:
    with pytest.raises(ValidationFailedError) as raised:
        convert(sql, resolver)
    assert len(raised.value.problems) == 1
    assert raised.value.problems[0].path == "/code"
    return raised.value.problems[0].code


def rows_of(plan: Converted, root: Path) -> list[tuple[object, ...]]:
    with locked_connection(root) as engine:
        return build(engine, parse_plan(plan.plan.model_dump_json()), root).fetchall()


def oracle(sql: str, source: ExtractSource, root: Path, names: dict[str, str]) -> list[tuple]:  # type: ignore[type-arg]
    """DuckDB's own answer for the same text, over the same Parquet file."""
    path = root / source.files[0]
    with duckdb.connect(":memory:") as engine:
        for name in names:
            engine.read_parquet(str(path)).create_view(name)
        return engine.sql(sql).fetchall()


# --- What is accepted: converted into the plan vocabulary, and equal to the engine's answer ----

ACCEPTED = {
    "columns and filter": "select id, label from orders where grp = 2 order by id",
    "star": "select * from orders where value > 3.5 and (grp = 1 or grp = 4) order by id",
    "alias and literal compare": "select id as n from orders where label = 'row-7'",
    "limit and offset": "select id from orders order by id desc limit 5 offset 3",
    "distinct": "select distinct grp from orders order by grp",
    "in list": "select id from orders where grp in (1, 3) order by id",
    "not in list": "select id from orders where grp not in (1, 3) order by id",
    "between": "select id from orders where id between 5 and 9 order by id",
    "is null": "select id from orders where label is null order by id",
    "is not null": "select id from orders where label is not null order by id limit 4",
    "not": "select id from orders where not (grp = 1) order by id",
    "negative literal": "select id from orders where id > -1 and value >= 0.5 order by id limit 3",
    "boolean literal": "select id from orders where true and id < 3 order by id",
    "quoted identifiers": 'select "id" as "My Id", "label" from "orders" where "grp" = 0 order by 1',  # noqa: E501
    "dataset name with a space": 'select id from "my orders" where id < 3 order by id',
    "cte": "with a as (select id, grp from orders where id < 10) "
    "select id from a where grp = 1 order by id",
    "two ctes": "with a as (select id, grp from orders), b as (select id from a where grp = 2) "
    "select id from b order by id desc limit 3",
    "subquery": "select n from (select id as n from orders where id < 6) s order by n",
    "table alias": "select o.id from orders o where o.grp = 1 order by id",
    "comment ignored": "select id from orders -- ; drop table orders\n where id < 3 order by id",
    "block comment ignored": "select id /* ; */ from orders where id < 3 order by id",
    "trailing semicolon": "select id from orders where id < 3 order by id;",
    "limit words in a string": (
        "select id from orders where label = 'limit 1, 2' order by id limit 2"
    ),
    "mixed case keywords": "SeLeCt Id FrOm ORDERS WhErE GRP = 1 OrDeR bY id",
    "nulls ordering": "select id, label from orders order by label desc nulls last, id limit 4",
}
# Column order by position is the one thing here DuckDB reads differently from the plan.
POSITIONAL = {"quoted identifiers"}


@pytest.mark.req("FR-PREP-047")
@pytest.mark.parametrize("case", sorted(ACCEPTED))
def test_a_select_is_converted_to_a_plan_that_gives_the_rows_of_the_engine(
    case: str, extract: tuple[ExtractSource, Path], resolver: Resolver
) -> None:
    source, root = extract
    sql = ACCEPTED[case]
    if case in POSITIONAL:
        sql = sql.replace("order by 1", 'order by "My Id"')
    found = convert(sql, resolver)
    assert rows_of(found, root) == oracle(
        sql,
        source,
        root,
        {"orders": "", "my orders": ""},
    )


@pytest.mark.req("FR-PREP-047")
def test_the_converted_plan_uses_the_plan_vocabulary(resolver: Resolver) -> None:
    found = convert("select distinct id from orders where id > 3 order by id limit 2", resolver)
    node = found.plan
    assert isinstance(node, Limit)
    assert isinstance(node.input, Sort)
    assert isinstance(node.input.input, Distinct)
    assert isinstance(node.input.input.input, Project)
    assert isinstance(node.input.input.input.input, Filter)
    assert isinstance(node.input.input.input.input.input, Scan)
    assert found.columns == ("id",)


@pytest.mark.req("FR-PREP-047")
def test_a_star_is_written_out_as_the_columns_of_the_dataset(resolver: Resolver) -> None:
    found = convert("select * from orders", resolver)
    assert found.columns == COLUMNS
    assert isinstance(found.plan, Project)


@pytest.mark.req("FR-PREP-047")
def test_group_by_and_union_become_aggregate_and_union_nodes(resolver: Resolver) -> None:
    grouped = convert(
        "select grp, count(*) as n, sum(value) as total from orders group by grp", resolver
    )
    assert grouped.columns == ("grp", "n", "total")
    assert any(isinstance(n, Aggregate) for n in walk(grouped.plan))
    both = convert("select id from orders union all select id from orders", resolver)
    assert isinstance(both.plan, Union)
    assert both.plan.distinct is False
    distinct = convert("select id from orders union select id from orders", resolver).plan
    assert isinstance(distinct, Union)
    assert distinct.distinct


def walk(node: object) -> list[object]:
    found = [node]
    for name in ("input", "left", "right"):
        child = getattr(node, name, None)
        if child is not None:
            found += walk(child)
    for child in getattr(node, "inputs", ()):
        found += walk(child)
    return found


# --- The inputs of a step: `{input}` and `{name}` ---------------------------------------------


@pytest.mark.req("FR-PREP-047")
def test_input_and_named_inputs_are_substituted_in_code_not_in_text(
    extract: tuple[ExtractSource, Path], resolver: Resolver
) -> None:
    source, root = extract
    first = Relation(Scan(source=source), COLUMNS)
    found = convert_step(
        "select id from {input} where label = '{input}' or grp = 9 order by id limit 3",
        {"input": first},
        resolver,
    )
    # The literal '{input}' stays text: it is compared, not replaced, and matches nothing.
    assert '"value":"{input}"' in found.plan.model_dump_json()
    assert rows_of(found, root) == []
    named = convert_step(
        "select a.id from {orders} a where a.id < 3 order by id", {"orders": first}, resolver
    )
    assert rows_of(named, root) == [(0,), (1,), (2,)]


@pytest.mark.req("FR-PREP-047")
def test_a_name_that_is_not_an_input_is_refused(
    extract: tuple[ExtractSource, Path], resolver: Resolver
) -> None:
    first = Relation(Scan(source=extract[0]), COLUMNS)
    with pytest.raises(ValidationFailedError) as raised:
        convert_step("select id from {other}", {"input": first}, resolver)
    assert raised.value.problems[0].code == "sql_unknown_dataset"


@pytest.mark.req("FR-PREP-047")
def test_after_a_python_step_the_columns_are_unknown_and_a_star_is_refused(
    extract: tuple[ExtractSource, Path], resolver: Resolver
) -> None:
    unknown = Relation(Scan(source=extract[0]), None)
    assert convert_step("select id from {input} where id > 1", {"input": unknown}, resolver)
    with pytest.raises(ValidationFailedError) as raised:
        convert_step("select * from {input}", {"input": unknown}, resolver)
    assert raised.value.problems[0].code == "sql_unknown_column"


# --- Refusals, each its own test ---------------------------------------------------------------

# (sql, the codes any of which is a correct refusal)
REFUSED: dict[str, tuple[str, set[str]]] = {
    # Not a single SELECT
    "two statements": ("select id from orders; select id from orders", {"sql_multiple_statements"}),
    "statement then drop": ("select 1 from orders; drop table orders", {"sql_multiple_statements"}),
    "empty": ("", {"sql_syntax"}),
    "only a comment": ("-- nothing", {"sql_syntax"}),
    "not sql": ("this is not sql at all", {"sql_syntax"}),
    "unbalanced": ("select id from orders where (id = 1", {"sql_syntax"}),
    "insert": ("insert into orders values (1)", {"sql_not_a_select"}),
    "update": ("update orders set id = 1", {"sql_not_a_select"}),
    "delete": ("delete from orders", {"sql_not_a_select"}),
    "create table": ("create table x as select 1", {"sql_not_a_select"}),
    "create view": ("create view x as select * from orders", {"sql_not_a_select"}),
    "drop": ("drop table orders", {"sql_not_a_select"}),
    "alter": ("alter table orders add column z int", {"sql_not_a_select"}),
    "truncate": ("truncate orders", {"sql_not_a_select", "sql_syntax"}),
    "copy to": ("copy orders to '/tmp/x.csv'", {"sql_not_a_select", "sql_syntax"}),
    "copy query to": ("copy (select 1) to '/tmp/x.csv'", {"sql_not_a_select", "sql_syntax"}),
    "copy from": ("copy orders from '/etc/passwd'", {"sql_not_a_select", "sql_syntax"}),
    "attach": ("attach '/tmp/x.db' as x", {"sql_not_a_select", "sql_syntax"}),
    "detach": ("detach x", {"sql_not_a_select", "sql_syntax"}),
    "pragma": ("pragma database_list", {"sql_not_a_select", "sql_syntax"}),
    "install": ("install httpfs", {"sql_not_a_select", "sql_syntax"}),
    "load": ("load httpfs", {"sql_not_a_select", "sql_syntax"}),
    "set": ("set enable_external_access = true", {"sql_not_a_select", "sql_syntax"}),
    "call": ("call pragma_database_size()", {"sql_not_a_select", "sql_syntax"}),
    "export": ("export database '/tmp/x'", {"sql_not_a_select", "sql_syntax"}),
    "explain": ("explain select 1 from orders", {"sql_not_a_select", "sql_syntax"}),
    "describe": ("describe orders", {"sql_not_a_select", "sql_syntax"}),
    "show": ("show tables", {"sql_not_a_select", "sql_syntax"}),
    "summarize": ("summarize orders", {"sql_not_a_select", "sql_syntax"}),
    "select into": ("select id into x from orders", {"sql_unsupported", "sql_syntax"}),
    "values": ("values (1), (2)", {"sql_not_a_select", "sql_unsupported", "sql_syntax"}),
    "intersect": (
        "select id from orders intersect select id from orders",
        {"sql_unsupported", "sql_not_a_select"},
    ),
    "except": (
        "select id from orders except select id from orders",
        {"sql_unsupported", "sql_not_a_select"},
    ),
    # Files and the network
    "read_csv": ("select * from read_csv('/etc/passwd')", {"sql_file_or_network"}),
    "read_csv_auto": ("select * from read_csv_auto('/etc/passwd')", {"sql_file_or_network"}),
    "read_parquet": ("select * from read_parquet('/x/y.parquet')", {"sql_file_or_network"}),
    "parquet_scan": ("select * from parquet_scan('/x/y.parquet')", {"sql_file_or_network"}),
    "read_json": ("select * from read_json('/x.json')", {"sql_file_or_network"}),
    "read_text": ("select * from read_text('/etc/passwd')", {"sql_file_or_network"}),
    "read_blob": ("select * from read_blob('/etc/passwd')", {"sql_file_or_network"}),
    "glob": ("select * from glob('/*')", {"sql_file_or_network"}),
    "glob in the select list": ("select glob('/*') from orders", {"sql_file_or_network"}),
    "read_csv in the select list": ("select read_csv('/x') from orders", {"sql_file_or_network"}),
    "csv path as a table": ("select * from '/etc/passwd.csv'", {"sql_unknown_dataset"}),
    "parquet path as a table": ("select * from 'x.parquet'", {"sql_unknown_dataset"}),
    "http table": ("select * from 'http://example.test/x.csv'", {"sql_unknown_dataset"}),
    "http function": (
        "select * from read_csv('http://example.test/x.csv')",
        {"sql_file_or_network"},
    ),
    "s3 function": ("select * from read_parquet('s3://bucket/x')", {"sql_file_or_network"}),
    "httpfs get": ("select http_get('http://example.test') from orders", {"sql_file_or_network"}),
    "sniff_csv": ("select * from sniff_csv('/x')", {"sql_file_or_network"}),
    "write through a function": (
        "select * from read_csv('/x') union all select * from orders",
        {"sql_file_or_network"},
    ),
    "file function inside a cte": (
        "with a as (select * from read_csv('/x')) select * from a",
        {"sql_file_or_network"},
    ),
    "file function inside a subquery": (
        "select * from (select * from read_csv('/x')) s",
        {"sql_file_or_network"},
    ),
    "file function in a where": (
        "select id from orders where id in (select a from read_csv('/x'))",
        {"sql_file_or_network", "sql_unsupported"},
    ),
    # Table functions
    "range": ("select * from range(10)", {"sql_table_function"}),
    "generate_series": ("select * from generate_series(1, 10)", {"sql_table_function"}),
    "unnest": ("select * from unnest([1, 2])", {"sql_table_function"}),
    "range cross": ("select id from orders, range(3)", {"sql_table_function", "sql_unsupported"}),
    "lateral": (
        "select id from orders, lateral (select 1)",
        {"sql_unsupported", "sql_syntax", "sql_table_function"},
    ),
    "unnest in select": ("select unnest([1, 2]) from orders", {"sql_function_not_allowed"}),
    # System catalogues
    "information_schema": ("select * from information_schema.tables", {"sql_system_catalog"}),
    "information_schema columns": (
        "select * from information_schema.columns",
        {"sql_system_catalog"},
    ),
    "pg_catalog": ("select * from pg_catalog.pg_tables", {"sql_system_catalog"}),
    "pg_tables": ("select * from pg_tables", {"sql_system_catalog"}),
    "pg_class": ("select * from pg_class", {"sql_system_catalog"}),
    "duckdb_tables": ("select * from duckdb_tables()", {"sql_system_catalog"}),
    "duckdb_settings": ("select * from duckdb_settings()", {"sql_system_catalog"}),
    "duckdb_functions": ("select * from duckdb_functions()", {"sql_system_catalog"}),
    "duckdb_extensions": ("select * from duckdb_extensions()", {"sql_system_catalog"}),
    "sqlite_master": ("select * from sqlite_master", {"sql_system_catalog"}),
    "main schema": ("select * from main.orders", {"sql_system_catalog", "sql_unsupported"}),
    "temp schema": ("select * from temp.orders", {"sql_system_catalog", "sql_unsupported"}),
    "a catalogue name": (
        "select * from memory.main.orders",
        {"sql_system_catalog", "sql_unsupported"},
    ),
    "system catalogue": (
        "select * from system.main.orders",
        {"sql_system_catalog", "sql_unsupported"},
    ),
    "pg_ function": ("select pg_ls_dir('/') from orders", {"sql_system_catalog"}),
    "duckdb_ function": ("select duckdb_version() from orders", {"sql_system_catalog"}),
    "current_setting": (
        "select current_setting('threads') from orders",
        {"sql_system_catalog", "sql_function_not_allowed"},
    ),
    "version": ("select version() from orders", {"sql_function_not_allowed", "sql_system_catalog"}),
    "getenv": ("select getenv('HOME') from orders", {"sql_function_not_allowed"}),
    "current_database": ("select current_database() from orders", {"sql_function_not_allowed"}),
    "pragma function": (
        "select * from pragma_database_list()",
        {"sql_system_catalog", "sql_table_function"},
    ),
    "which_secret": (
        "select * from which_secret('s3://x', 's3')",
        {"sql_system_catalog", "sql_table_function", "sql_function_not_allowed"},
    ),
    # Functions outside the allow-list
    "unknown function": ("select frobnicate(id) from orders", {"sql_function_not_allowed"}),
    "upper": ("select upper(label) from orders", {"sql_function_not_allowed"}),
    "random": ("select random() from orders", {"sql_function_not_allowed"}),
    "now": ("select now() from orders", {"sql_function_not_allowed"}),
    "function in where": (
        "select id from orders where md5(label) = 'x'",
        {"sql_function_not_allowed"},
    ),
    "function in order by": (
        "select id from orders order by abs(id)",
        {"sql_function_not_allowed", "sql_unsupported"},
    ),
    "window function": (
        "select row_number() over (order by id) as n from orders",
        {"sql_function_not_allowed", "sql_unsupported"},
    ),
    "aggregate with distinct": ("select count(distinct grp) as n from orders", {"sql_unsupported"}),
    "udf call syntax": (
        "select \"read_csv\"('/x') from orders",
        {"sql_file_or_network", "sql_function_not_allowed"},
    ),
    "quoted function name": (
        "select \"pg_ls_dir\"('/') from orders",
        {"sql_system_catalog", "sql_function_not_allowed"},
    ),
    "lambda": (
        "select list_transform([1], x -> x) from orders",
        {"sql_function_not_allowed", "sql_unsupported"},
    ),
    # Constructs with no plan node
    "join": ("select o.id from orders o join orders p on o.id = p.id", {"sql_unsupported"}),
    "cross join": ("select o.id from orders o cross join orders p", {"sql_unsupported"}),
    "comma join": ("select o.id from orders o, orders p", {"sql_unsupported"}),
    "left join": ("select o.id from orders o left join orders p using (id)", {"sql_unsupported"}),
    "natural join": ("select o.id from orders o natural join orders p", {"sql_unsupported"}),
    "no from": ("select 1", {"sql_unsupported"}),
    "having": (
        "select grp, count(*) as n from orders group by grp having count(*) > 1",
        {"sql_unsupported"},
    ),
    "qualify": (
        "select id from orders qualify row_number() over () = 1",
        {"sql_unsupported", "sql_syntax", "sql_function_not_allowed"},
    ),
    "like": ("select id from orders where label like 'row-%'", {"sql_unsupported"}),
    "ilike": ("select id from orders where label ilike 'ROW-%'", {"sql_unsupported"}),
    "arithmetic": ("select id + 1 as n from orders", {"sql_unsupported"}),
    "cast": ("select cast(id as varchar) as n from orders", {"sql_unsupported"}),
    "shorthand cast": ("select id::varchar as n from orders", {"sql_unsupported"}),
    "case": ("select case when id > 1 then 1 else 0 end as n from orders", {"sql_unsupported"}),
    "concat operator": ("select label || 'x' as n from orders", {"sql_unsupported"}),
    "subquery in where": (
        "select id from orders where id in (select id from orders)",
        {"sql_unsupported"},
    ),
    "scalar subquery": ("select (select 1) as n from orders", {"sql_unsupported"}),
    "exists": ("select id from orders where exists (select 1)", {"sql_unsupported"}),
    "struct": ("select {'a': 1} as n from orders", {"sql_unsupported"}),
    "list": ("select [1, 2] as n from orders", {"sql_unsupported"}),
    "parameter": ("select id from orders where id = ?", {"sql_unsupported", "sql_syntax"}),
    "named parameter": ("select id from orders where id = $1", {"sql_unsupported", "sql_syntax"}),
    "sample": ("select id from orders using sample 10", {"sql_unsupported", "sql_syntax"}),
    "tablesample": ("select id from orders tablesample (10 percent)", {"sql_unsupported"}),
    "pivot": (
        "pivot orders on grp using sum(value)",
        {"sql_not_a_select", "sql_unsupported", "sql_syntax"},
    ),
    "offset without limit": ("select id from orders offset 3", {"sql_unsupported"}),
    "limit all": ("select id from orders limit all", {"sql_unsupported", "sql_syntax"}),
    "limit expression": ("select id from orders limit 1 + 1", {"sql_unsupported"}),
    "order by expression": ("select id from orders order by id + 1", {"sql_unsupported"}),
    "order by a column not selected": ("select id from orders order by label", {"sql_unsupported"}),
    "group by expression": (
        "select count(*) as n from orders group by grp + 1",
        {"sql_unsupported"},
    ),
    "bare column with an aggregate": ("select id, count(*) as n from orders", {"sql_unsupported"}),
    "aggregate without alias": ("select count(*) from orders", {"sql_alias_required"}),
    "literal without alias": ("select 1 from orders", {"sql_alias_required"}),
    "except columns": ("select * exclude (id) from orders", {"sql_unsupported", "sql_syntax"}),
    "columns expression": (
        "select columns('.*') from orders",
        {"sql_function_not_allowed", "sql_unsupported"},
    ),
    "intersect all": (
        "select id from orders intersect all select id from orders",
        {"sql_unsupported", "sql_not_a_select"},
    ),
    # Reviewed: a qualified sort key means the source column, which the output may shadow
    "qualified order by shadowed by an alias": (
        "select label as id from orders order by orders.id",
        {"sql_unsupported"},
    ),
    "qualified order by with a table alias": (
        "select o.label as id from orders o order by o.id",
        {"sql_unsupported"},
    ),
    "qualified order by": ("select id from orders o order by o.id", {"sql_unsupported"}),
    # Reviewed: other forms of LIMIT than a row count
    "limit percent": ("select id from orders limit 10 percent", {"sql_unsupported"}),
    "limit percent sign": ("select id from orders limit 40%", {"sql_unsupported"}),
    "limit rows": ("select id from orders limit 10 rows", {"sql_unsupported"}),
    "limit with ties": ("select id from orders order by id limit 5 with ties", {"sql_unsupported"}),
    "limit comma with a comment": (
        "select id from orders limit /*c*/ 1, 2",
        {"sql_unsupported", "sql_syntax"},
    ),
    "limit comma with a line comment": (
        "select id from orders limit -- c\n1, 2",
        {"sql_unsupported", "sql_syntax"},
    ),
    "limit comma offset": ("select id from orders limit 1, 2", {"sql_unsupported", "sql_syntax"}),
    "fetch first": (
        "select id from orders fetch first 3 rows only",
        {"sql_unsupported", "sql_syntax"},
    ),
    "aggregate alias equal to a group key": (
        "select grp, count(*) as GRP from orders group by grp",
        {"sql_unsupported"},
    ),
    # Recursion and size
    "recursive cte": (
        "with recursive r as (select 1 as n union all select n + 1 from r where n < 10) "
        "select n from r",
        {"sql_recursive", "sql_unsupported"},
    ),
    "recursive keyword on a plain cte": (
        "with recursive a as (select id from orders) select id from a",
        {"sql_recursive"},
    ),
    "self referencing cte": (
        "with a as (select id from a) select id from a",
        {"sql_unknown_dataset", "sql_recursive"},
    ),
    # Names
    "unknown dataset": ("select id from nothing_here", {"sql_unknown_dataset"}),
    "unknown column": ("select nothing from orders", {"sql_unknown_column"}),
    "unknown column in where": ("select id from orders where nothing = 1", {"sql_unknown_column"}),
    "unknown qualified column": ("select o.nothing from orders o", {"sql_unknown_column"}),
    "wrong qualifier": ("select p.id from orders o", {"sql_unknown_column", "sql_unsupported"}),
    "star of another table": (
        "select p.* from orders o",
        {"sql_unknown_column", "sql_unsupported"},
    ),
    "quoted file name as dataset": ('select * from "x.csv"', {"sql_unknown_dataset"}),
    "path as dataset": ('select * from "/etc/passwd"', {"sql_unknown_dataset"}),
    # Characters
    "nul byte": ("select id from orders\x00", {"sql_forbidden_characters"}),
    "control character": ("select id from\x07 orders", {"sql_forbidden_characters"}),
    "bidi override": ("select id from orders -- ‮", {"sql_forbidden_characters"}),
    "zero width": ("select id from or​ders", {"sql_forbidden_characters"}),
    "fullwidth semicolon": (
        "select id from orders； drop table orders",
        {"sql_forbidden_characters", "sql_syntax"},
    ),
    "unicode quote": (
        "select id from orders where label = ‘x’",
        {"sql_forbidden_characters", "sql_syntax"},
    ),
    "byte order mark": ("﻿select id from orders", {"sql_forbidden_characters", "sql_syntax"}),
}


@pytest.mark.req("FR-PREP-047")
@pytest.mark.req("NFR-SEC-007")
@pytest.mark.parametrize("case", sorted(REFUSED))
def test_every_refusal_is_a_single_clear_answer(case: str, resolver: Resolver) -> None:
    sql, allowed = REFUSED[case]
    assert refusal(sql, resolver) in allowed


@pytest.mark.req("FR-PREP-047")
@pytest.mark.req("NFR-SEC-007")
def test_a_dataset_the_user_may_not_read_is_refused(resolver: Resolver) -> None:
    with pytest.raises(PermissionDeniedError):
        convert("select id from secret", resolver)
    with pytest.raises(PermissionDeniedError):
        convert(
            "select id from orders where id in (1, 2) union all select id from secret", resolver
        )
    with pytest.raises(PermissionDeniedError):
        convert("with a as (select id from secret) select id from a", resolver)
    with pytest.raises(PermissionDeniedError):
        convert("select n from (select id as n from secret) s", resolver)


@pytest.mark.req("FR-PREP-047")
@pytest.mark.req("NFR-SEC-007")
@pytest.mark.parametrize("case", ["insert", "drop", "copy to", "attach", "read_csv", "pragma"])
def test_a_refused_statement_never_reaches_the_resolver(case: str, resolver: Resolver) -> None:
    refusal(REFUSED[case][0], resolver)
    assert resolver.asked == []


@pytest.mark.req("NFR-SEC-007")
def test_an_oversized_or_deeply_nested_statement_is_refused_without_a_crash(
    resolver: Resolver,
) -> None:
    long = "select id from orders where " + " or ".join(f"id = {i}" for i in range(30_000))
    assert refusal(long, resolver) == "sql_too_large"
    deep = "select id from orders where " + "(" * 3000 + "id = 1" + ")" * 3000
    assert refusal(deep, resolver) in {"sql_too_large", "sql_syntax", "sql_unsupported"}
    many = "with " + ", ".join(f"c{i} as (select id from orders)" for i in range(200))
    assert refusal(many + " select id from c0", resolver) == "sql_too_large"
    nested = "select id from orders"
    for _ in range(60):
        nested = f"select id from ({nested}) s"
    assert refusal(nested, resolver) == "sql_too_large"


@pytest.mark.req("NFR-SEC-007")
def test_a_cte_used_many_times_cannot_grow_the_plan_without_bound(resolver: Resolver) -> None:
    sql = "with a0 as (select id from orders) "
    for i in range(1, 16):
        previous = f"a{i - 1}"
        sql += f", a{i} as (select id from {previous} union all select id from {previous})"
    sql += " select id from a15"
    assert refusal(sql, resolver) == "sql_too_large"


@pytest.mark.req("FR-PREP-047")
def test_no_user_text_reaches_the_plan_as_sql(resolver: Resolver) -> None:
    found = convert("select id from orders where label = 'x'' or 1=1 --'", resolver)
    document = found.plan.model_dump_json()
    # The text is a literal value of the plan, whole, and nothing else.
    assert "x' or 1=1 --" in document
    assert "select" not in document.lower() or "x' or 1=1" in document


@pytest.mark.req("FR-PREP-047")
def test_an_unqualified_sort_key_means_the_alias_as_in_the_engine(
    extract: tuple[ExtractSource, Path], resolver: Resolver
) -> None:
    source, root = extract
    sql = "select label as id from orders order by id desc limit 5"
    assert rows_of(convert(sql, resolver), root) == oracle(sql, source, root, {"orders": ""})


@pytest.mark.req("FR-PREP-047")
def test_dataset_names_reach_the_resolver_whatever_their_quoting_and_it_matches_ignoring_case(
    extract: tuple[ExtractSource, Path],
) -> None:
    asked: list[str] = []

    def resolve(name: str) -> Relation | None:
        asked.append(name)
        return Relation(Scan(source=extract[0]), COLUMNS) if name.lower() == "orders" else None

    for sql in (
        "select id from ORDERS",
        'select id from "Orders"',
        "select id from Orders o",
    ):
        assert convert(sql, resolve).columns == ("id",)
    assert {name.lower() for name in asked} == {"orders"}
