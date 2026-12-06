# SPDX-License-Identifier: AGPL-3.0-or-later
"""The generated expressions carry no text of the caller into a query (NFR-SEC-008, WP-M2-06
acceptance criterion 3), and the functions of the current user read the security context and
nothing else (FR-WS-041). A hostile column name or string literal is a name or a value, never
SQL: it cannot change what the query does."""

import json
from pathlib import Path
from typing import Any

import duckdb
import pytest
from datalab_common.errors import PermissionDeniedError, ValidationFailedError
from datalab_query.planner.plan import (
    Call,
    Column,
    Literal,
    Project,
    ProjectItem,
    Scan,
    parse_plan,
)
from datalab_query.sqlgen.expressions import Stager, UserFacts
from datalab_query.sqlgen.relation import build
from pydantic import TypeAdapter, ValidationError

from .exprkit import Columns, compile_plan, evaluate, run_plan, write_table

HOSTILE_NAMES = [
    'a"]]; DROP TABLE t; --',  # a name with a quote and a bracket, as the expression writes it
    "x' OR '1'='1",
    'q"uote',
    "semi;colon -- comment /* open",
    "ünïcode ☃",
    "__dl_v1",  # the name of a column the stages add
    "__dl_f2",
    "with space",
    "*",  # a star is not every column
    "a.b",  # a dot is not a field
    "Select",
]
HOSTILE_LITERALS = [
    "'; DROP TABLE t; --",
    '" OR 1=1 --',
    "x'' OR ''1''=''1",
    "\\'; SELECT 1; --",
    "%s %(name)s ${x} {0}",
    "\x00\n\t",
]


def tables(connection: duckdb.DuckDBPyConnection) -> list[Any]:
    return connection.execute("SELECT table_name FROM duckdb_tables()").fetchall()


def written(name: str) -> str:
    """A column name as the expression writes it between brackets."""
    return "[" + name.replace("]", "]]") + "]"


@pytest.mark.req("NFR-SEC-008", "FR-EXPR-006")
@pytest.mark.parametrize("name", HOSTILE_NAMES)
def test_a_hostile_column_name_is_a_name(tmp_path: Path, name: str) -> None:
    columns: Columns = {name: ("integer", [1, 2, None]), "plain": ("text", ["a", "b", "c"])}
    source = write_table(tmp_path, columns)
    engine = duckdb.connect(":memory:", config={"threads": 1})
    plan, _ = compile_plan(f"{written(name)} + 1", columns)
    values, warnings = run_plan(tmp_path, source, plan, connection=engine)
    assert values == [2, 3, 1]
    assert warnings == []
    assert tables(engine) == []
    # Used in a comparison and a condition, with a text of its own.
    plan, _ = compile_plan(f'IF({written(name)} > 1, "yes", "no")', columns)
    assert run_plan(tmp_path, source, plan, connection=engine)[0] == ["no", "yes", "no"]
    assert tables(engine) == []


@pytest.mark.req("NFR-SEC-008", "FR-EXPR-006")
@pytest.mark.parametrize("literal", HOSTILE_LITERALS)
def test_a_hostile_string_literal_is_a_value(tmp_path: Path, literal: str) -> None:
    columns: Columns = {"t": ("text", [literal, "other", None])}
    source = write_table(tmp_path, columns)
    engine = duckdb.connect(":memory:", config={"threads": 1})
    quoted = '"' + literal.replace('"', '""') + '"'
    for text, expected in [
        (f"[t] = {quoted}", [True, False, False]),
        (f'IF([t] = {quoted}, {quoted}, "no")', [literal, "no", "no"]),
        (f"[t] & {quoted}", [literal + literal, "other" + literal, literal]),
        (f"SWITCH([t], {quoted}, 1, 0)", [1, 0, 0]),
    ]:
        plan, _ = compile_plan(text, columns)
        assert run_plan(tmp_path, source, plan, connection=engine)[0] == expected, text
    assert tables(engine) == []
    # The query the engine would run holds the literal only as one quoted value.
    plan, _ = compile_plan(f"[t] = {quoted}", columns)
    built = build(
        engine,
        Project(input=Scan(source=source), items=(ProjectItem(expression=plan, alias="r"),)),
        tmp_path,
    )
    sql = built.sql_query()
    assert "'" + literal.replace("'", "''") + "'" in sql or literal.replace("'", "''") in sql
    assert "DROP TABLE" not in sql.replace(literal.replace("'", "''"), "")


@pytest.mark.req("NFR-SEC-008")
def test_the_stages_do_not_collide_with_the_names_of_the_data(tmp_path: Path) -> None:
    columns: Columns = {"__dl_v1": ("integer", [1, 2]), "__dl_f2": ("integer", [3, 4])}
    outcome = evaluate(tmp_path, "([__dl_v1] + [__dl_f2]) / ([__dl_v1] - 1)", columns)
    assert outcome.values == [None, 6.0]
    assert outcome.warnings == {"division_by_zero": 1}


@pytest.mark.req("NFR-SEC-008")
def test_a_plan_outside_the_vocabulary_is_refused() -> None:
    adapter = TypeAdapter(Any)  # noqa: F841 - documents that the vocabulary is the plan model's
    for hostile in (
        {"kind": "call", "op": "load_extension", "type": "text", "args": []},
        {"kind": "call", "op": "add", "type": "integer; DROP TABLE t", "args": []},
        {"kind": "call", "op": "add", "type": "integer", "of": "x; --", "args": []},
        {"kind": "sql", "text": "1; DROP TABLE t"},
        {"kind": "call", "op": "add", "type": "integer", "args": [], "sql": "1"},
    ):
        plan = {
            "node": "project",
            "input": {"node": "scan", "source": {"kind": "connector", "stream_id": "s"}},
            "items": [{"expression": hostile, "alias": "r"}],
        }
        with pytest.raises(ValidationError):
            parse_plan(json.dumps(plan))


@pytest.mark.req("NFR-SEC-008")
def test_a_column_name_of_the_plan_that_is_not_in_the_data_is_an_error_not_a_query(
    tmp_path: Path,
) -> None:
    columns: Columns = {"a": ("integer", [1])}
    source = write_table(tmp_path, columns)
    engine = duckdb.connect(":memory:", config={"threads": 1})
    plan = Call(
        op="add",
        type="integer",
        args=(Column(name='a" FROM t; DROP TABLE t; --'), Literal(value=1)),
    )
    with pytest.raises(duckdb.Error):
        run_plan(tmp_path, source, plan, connection=engine)
    assert tables(engine) == []


@pytest.mark.req("NFR-SEC-008", "FR-EXPR-006")
def test_an_expression_too_large_for_one_query_is_refused(tmp_path: Path) -> None:
    columns: Columns = {"a": ("integer", [1])}
    source = write_table(tmp_path, columns)
    big: Any = Column(name="a")
    for _ in range(300):
        big = Call(op="add", type="integer", args=(big, big))  # 2^300 nodes written as a graph
    engine = duckdb.connect(":memory:", config={"threads": 1})
    with pytest.raises(ValidationFailedError):
        run_plan(tmp_path, source, big, connection=engine)


# --- The current user ------------------------------------------------------------------------

FACTS = UserFacts(
    email="ana@example.com",
    groups=("analysts", "Staff"),
    attributes={"region": "West", "note": "'; DROP TABLE t; --"},
)


@pytest.mark.req("FR-WS-041", "FR-EXPR-004")
def test_the_user_functions_read_the_security_context(tmp_path: Path) -> None:
    columns: Columns = {"k": ("text", ["region", "note", "missing", None])}
    source = write_table(tmp_path, columns)
    expected = {
        "USEREMAIL()": ["ana@example.com"] * 4,
        "USERGROUPS()": ["Staff,analysts"] * 4,
        'USERINGROUP("analysts")': [True] * 4,
        'USERINGROUP("Staff")': [True] * 4,
        'USERINGROUP("staff")': [False] * 4,
        'USERINGROUP("admins")': [False] * 4,
        "USERINGROUP([k])": [False] * 4,
        'USERATTRIBUTE("region")': ["West"] * 4,
        "USERATTRIBUTE([k])": ["West", "'; DROP TABLE t; --", None, None],
    }
    for text, values in expected.items():
        outcome = evaluate(tmp_path, text, columns, user=FACTS, source=source)
        assert outcome.values == values, text
    # An attribute the user lacks is empty, and counted.
    outcome = evaluate(tmp_path, 'USERATTRIBUTE("nope")', columns, user=FACTS, source=source)
    assert outcome.values == [None] * 4
    assert outcome.warnings == {"missing_attribute": 4}


@pytest.mark.req("FR-WS-041", "NFR-SEC-008")
def test_a_text_of_the_plan_cannot_stand_for_the_user(tmp_path: Path) -> None:
    columns: Columns = {"e": ("text", ["root@example.com", "ana@example.com"])}
    source = write_table(tmp_path, columns)
    # A column or a literal that looks like the user is compared with the real one.
    outcome = evaluate(tmp_path, "[e] = USEREMAIL()", columns, user=FACTS, source=source)
    assert outcome.values == [False, True]
    # The plan has no way to give the email: even a call with arguments gets no say.
    with pytest.raises(ValidationError):  # the plan model takes no operand for it
        Call(op="user_email", type="text", args=(Literal(value="root@example.com"),))
    plan = Call(op="user_email", type="text")
    values, _ = run_plan(tmp_path, source, plan, user=FACTS)
    assert values == ["ana@example.com"] * 2
    # Another user's facts give another answer to the same plan.
    other = UserFacts(email="bob@example.com")
    assert run_plan(tmp_path, source, plan, user=other)[0] == ["bob@example.com"] * 2


@pytest.mark.req("FR-WS-041", "NFR-SEC-001")
def test_the_user_functions_are_refused_without_a_security_context(tmp_path: Path) -> None:
    columns: Columns = {"k": ("text", ["a"])}
    for text in ("USEREMAIL()", "USERGROUPS()", 'USERATTRIBUTE("a")', 'USERINGROUP("a")'):
        with pytest.raises(PermissionDeniedError):
            evaluate(tmp_path, text, columns)


@pytest.mark.req("FR-WS-041", "NFR-SEC-001")
def test_a_rule_that_reads_an_attribute_the_user_lacks_grants_nothing(tmp_path: Path) -> None:
    columns: Columns = {"status": ("text", ["Paid", None, "Open", None])}
    source = write_table(tmp_path, columns)
    engine = duckdb.connect(":memory:", config={"threads": 1})
    rule, _ = compile_plan('[status] = USERATTRIBUTE("status")', columns)
    # Without the attribute the rule is "empty equals empty" for the empty statuses: a naive
    # translation would expose them (S3 G15, decision #211).
    naive, _ = run_plan(tmp_path, source, rule, user=UserFacts(attributes={}), connection=engine)
    assert naive == [None, None, None, None]
    from datalab_query.sqlgen import macros

    macros.install(engine)
    relation = engine.read_parquet(str(tmp_path / source.files[0]))
    stager = Stager(relation, UserFacts(attributes={}))
    (compiled,) = stager.compile([rule])
    granted = stager.relation.filter(stager.rule_predicate(compiled)).fetchall()
    assert granted == []
    # With the attribute, the rule grants the rows it matches.
    stager = Stager(relation, UserFacts(attributes={"status": "Paid"}))
    (compiled,) = stager.compile([rule])
    granted = stager.relation.filter(stager.rule_predicate(compiled)).fetchall()
    assert [row[1] for row in granted] == ["Paid"]
