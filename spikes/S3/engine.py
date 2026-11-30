# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: E501, S608
# Justification: the CREATE TABLE text is built from the fixed schema of schema.py and a repository path, never from input.
"""Runs compiled SQL on DuckDB over the sample model files (the spike's executor)."""

from pathlib import Path

import duckdb
import schema

MODEL = Path(__file__).resolve().parent / "model"
TYPES = {"int": "BIGINT", "num": "DOUBLE", "text": "VARCHAR", "date": "DATE", "bool": "BOOLEAN"}


def connect() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(":memory:")
    con.execute("SET threads = 2")
    for dataset, columns in schema.COLUMNS.items():
        spec = ", ".join(f"'{c}': '{TYPES[t]}'" for c, t in columns.items())
        path = (MODEL / f"{dataset}.csv").as_posix()
        con.execute(
            f"CREATE TABLE raw_{dataset} AS SELECT * FROM read_csv('{path}', header = true, columns = {{{spec}}})"
        )
    return con
