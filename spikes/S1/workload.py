# SPDX-License-Identifier: AGPL-3.0-or-later
"""The queries of the four scenarios of WP-S1, as the query service's SQL generator would write
them for the extract table `t` (query-engine.md). Every function takes the user's random stream and
the number of rows of the dataset, and returns SQL text."""

# ruff: noqa: S608
# S311: the random streams simulate users, they protect nothing. S608: the SQL is generated for a
# throwaway benchmark over a generated table, from fixed vocabularies; it holds no user input.
import random
from collections.abc import Callable

from generate import CATEGORY, CHANNEL, COUNTRY, CURRENCY, REGION, SEGMENT, STATUS

LOW_DIMS = ["country", "region", "channel", "category", "segment", "status", "payment", "currency"]
MID_DIMS = ["subcategory", "year(order_date)", "month(order_date)"]
MEASURES = [
    "sum(amount)",
    "avg(unit_price)",
    "count(*)",
    "sum(quantity)",
    "max(amount)",
    "sum(cost)",
    "avg(discount)",
]
SORT_COLUMNS = ["amount", "order_ts", "customer_id", "unit_price", "weight_kg", "comment"]
START = 2020


def _quote(values: list[str]) -> str:
    return ", ".join("'" + v + "'" for v in values)


def random_filters(rng: random.Random, count: int) -> list[str]:
    options: list[Callable[[], str]] = [
        lambda: f"order_date >= DATE '{rng.randint(START, START + 3)}-0{rng.randint(1, 9)}-01'",
        lambda: f"country IN ({_quote(rng.sample(COUNTRY, rng.randint(1, 12)))})",
        lambda: f"status = '{rng.choice(STATUS)}'",
        lambda: f"channel IN ({_quote(rng.sample(CHANNEL, rng.randint(1, 4)))})",
        lambda: f"amount > {rng.randint(5, 400)}",
        lambda: f"is_returned = {rng.choice(['true', 'false'])}",
        lambda: f"category IN ({_quote(rng.sample(CATEGORY, rng.randint(1, 8)))})",
        lambda: f"segment = '{rng.choice(SEGMENT)}'",
    ]
    return [pick() for pick in rng.sample(options, count)]


def aggregation(rng: random.Random, rows: int) -> str:
    """Group by one to three columns, two or three measures, one to three filters."""
    width = rng.randint(1, 3)
    pool = LOW_DIMS + MID_DIMS
    dims = rng.sample(pool, width)
    measures = rng.sample(MEASURES, rng.randint(2, 3))
    where = " AND ".join(random_filters(rng, rng.randint(1, 3)))
    group = ", ".join(str(i + 1) for i in range(width))
    return (
        f"SELECT {', '.join(dims)}, {', '.join(measures)} FROM t WHERE {where} "
        f"GROUP BY {group} ORDER BY {group}"
    )


def dashboard_page(rng: random.Random, rows: int) -> list[str]:
    """Twelve visuals sharing the page's filters: four indicators, three trends, three
    breakdowns, one table, one distribution."""
    page = " AND ".join(random_filters(rng, 2))
    where = f"WHERE {page}"
    queries = [
        f"SELECT sum(amount) FROM t {where}",
        f"SELECT count(*) FROM t {where}",
        f"SELECT avg(unit_price) FROM t {where}",
        f"SELECT sum(cost) / nullif(sum(amount), 0) FROM t {where}",
        f"SELECT year(order_date), month(order_date), sum(amount) FROM t {where} "
        "GROUP BY 1, 2 ORDER BY 1, 2",
        f"SELECT year(order_date), channel, sum(amount) FROM t {where} GROUP BY 1, 2 ORDER BY 1, 2",
        f"SELECT month(order_date), count(*), avg(discount) FROM t {where} GROUP BY 1 ORDER BY 1",
        f"SELECT country, sum(amount) FROM t {where} GROUP BY 1 ORDER BY 2 DESC LIMIT 10",
        f"SELECT category, sum(amount), sum(quantity) FROM t {where} GROUP BY 1 ORDER BY 2 DESC",
        f"SELECT segment, region, count(*) FROM t {where} GROUP BY 1, 2 ORDER BY 1, 2",
        f"SELECT subcategory, product, sum(amount) FROM t {where} "
        "GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 20",
        f"SELECT status, count(*) FROM t {where} GROUP BY 1 ORDER BY 2 DESC",
    ]
    return queries


def window_offset(rng: random.Random, rows: int) -> str:
    """A window of 100 rows at a random position, by OFFSET."""
    return f"SELECT * FROM t LIMIT 100 OFFSET {rng.randint(0, rows - 100)}"


def window_id(rng: random.Random, rows: int) -> str:
    """The same window by the dense row identifier `id`, which column statistics can prune."""
    first = rng.randint(0, rows - 100)
    return f"SELECT * FROM t WHERE id >= {first} AND id < {first + 100} ORDER BY id"


def sort_filter(rng: random.Random, rows: int) -> str:
    """The first page of a view sorted on one column, with up to two filters."""
    column = rng.choice(SORT_COLUMNS)
    direction = rng.choice(["ASC", "DESC"])
    count = rng.randint(0, 2)
    where = f"WHERE {' AND '.join(random_filters(rng, count))} " if count else ""
    return f"SELECT * FROM t {where}ORDER BY {column} {direction}, id LIMIT 100"


NARROW = "id, order_date, country, category, status, quantity, amount, customer_id"


def sort_filter_narrow(rng: random.Random, rows: int) -> str:
    """The same view with the eight columns a grid shows without scrolling sideways."""
    return sort_filter(rng, rows).replace("SELECT *", f"SELECT {NARROW}", 1)


def sort_scroll(rng: random.Random, rows: int) -> str:
    """Scrolling in a sorted view: a window at a random depth of the first 100,000 rows."""
    column = rng.choice(SORT_COLUMNS[:5])
    return f"SELECT * FROM t ORDER BY {column} DESC, id LIMIT 100 OFFSET {rng.randint(0, 100_000)}"


def aggregation_rls(rng: random.Random, rows: int) -> str:
    """An aggregation with the filter that a row-level security rewrite adds."""
    countries = _quote(rng.sample(COUNTRY, 10))
    region = rng.choice(REGION)
    currency = rng.choice(CURRENCY)
    rules = f"(country IN ({countries}) OR region = '{region}' OR currency = '{currency}')"
    return aggregation(rng, rows).replace(" WHERE ", f" WHERE {rules} AND ", 1)


SINGLE = {
    "aggregation": aggregation,
    "aggregation_rls": aggregation_rls,
    "window_offset": window_offset,
    "window_id": window_id,
    "sort_filter": sort_filter,
    "sort_filter_narrow": sort_filter_narrow,
    "sort_scroll": sort_scroll,
}
