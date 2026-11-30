# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: E501
# Justification: E501 - a corpus case is a code string kept whole, so that it reads as the edit it is
"""ml.impute: fill missing values (Python, pandas). 50 hand edits of the base code."""

from typing import Any

from .base import Builder

BASE = """df_imputed = df.copy()
df_imputed["Age"] = df_imputed["Age"].fillna(df_imputed["Age"].median())
df_imputed["City"] = df_imputed["City"].fillna("unknown")
df_imputed["Income"] = df_imputed["Income"].fillna(df_imputed["Income"].mean())"""

AGE = {"column": "Age", "strategy": "median"}
CITY = {"column": "City", "strategy": "constant", "value": "unknown"}
INCOME = {"column": "Income", "strategy": "mean"}
PARAMS = {"columns": [AGE, CITY, INCOME]}
L_AGE = 'df_imputed["Age"] = df_imputed["Age"].fillna(df_imputed["Age"].median())'
L_CITY = 'df_imputed["City"] = df_imputed["City"].fillna("unknown")'
L_INC = 'df_imputed["Income"] = df_imputed["Income"].fillna(df_imputed["Income"].mean())'


def build() -> list[dict[str, Any]]:
    b = Builder("ml.impute", "python", {"input": "df", "output": "df_imputed"}, BASE, PARAMS)
    b.same("format", L_AGE + "\n", L_AGE + "\n\n", "a blank line between statements")
    b.same("format", '\ndf_imputed["City"]', '\n\n\ndf_imputed["City"]', "several blank lines")
    b.same("format", '"unknown"', "'unknown'", "single quotes")
    b.same(
        "format",
        'df_imputed["Age"].median()',
        'df_imputed[ "Age" ].median( )',
        "spaces inside brackets",
    )
    b.same("format", "df.copy()", "df.copy( )", "space in the call")
    b.same("format", L_CITY, L_CITY + ";", "trailing semicolon")
    b.same("comment", L_AGE, L_AGE + "  # typical age", "trailing comment")
    b.same(
        "comment",
        "df_imputed = df.copy()",
        "# fill the holes\ndf_imputed = df.copy()",
        "comment above",
    )
    b.same(
        "format",
        L_AGE,
        'df_imputed["Age"] = df_imputed["Age"].fillna(\n    df_imputed["Age"].median()\n)',
        "a statement on three lines",
    )
    b.same(
        "format",
        L_AGE,
        'df_imputed["Age"] = (df_imputed["Age"]\n                     .fillna(df_imputed["Age"].median()))',
        "parenthesised chain",
    )
    b.chg(
        "reorder",
        L_AGE + "\n" + L_CITY,
        L_CITY + "\n" + L_AGE,
        {"columns": [CITY, AGE, INCOME]},
        "two statements exchanged",
    )
    b.chg("strategy", ".median()", ".mean()", {"columns.0.strategy": "mean"}, "median to mean")
    b.chg(
        "strategy",
        'df_imputed["Age"].median()',
        'df_imputed["Age"].mode()[0]',
        {"columns.0.strategy": "mode"},
        "median to mode",
    )
    b.chg(
        "strategy",
        'df_imputed["Income"].mean()',
        "0",
        {"columns.2": {"column": "Income", "strategy": "constant", "value": 0}},
        "mean to the constant 0",
    )
    b.chg(
        "strategy",
        'df_imputed["Income"].mean()',
        "-1",
        {"columns.2": {"column": "Income", "strategy": "constant", "value": -1}},
        "mean to a negative constant",
    )
    b.chg(
        "strategy",
        'df_imputed["Income"].mean()',
        "0.5",
        {"columns.2": {"column": "Income", "strategy": "constant", "value": 0.5}},
        "mean to a decimal constant",
    )
    b.chg(
        "strategy",
        'df_imputed["Income"].mean()',
        '""',
        {"columns.2": {"column": "Income", "strategy": "constant", "value": ""}},
        "mean to the empty string",
    )
    b.chg(
        "strategy",
        '"unknown"',
        'df_imputed["City"].mode()[0]',
        {"columns.1": {"column": "City", "strategy": "mode"}},
        "constant to mode",
    )
    b.chg("literal", '"unknown"', '"n/a"', {"columns.1.value": "n/a"}, "another constant text")
    b.chg(
        "literal",
        '"unknown"',
        '"say \\"hi\\""',
        {"columns.1.value": 'say "hi"'},
        "an escaped quote in the constant",
    )
    b.chg(
        "literal",
        '"unknown"',
        "1e3",
        {"columns.1": {"column": "City", "strategy": "constant", "value": 1000.0}},
        "an exponent literal is a float",
    )
    b.chg(
        "column",
        L_CITY,
        'df_imputed["Town"] = df_imputed["Town"].fillna("unknown")',
        {"columns.1.column": "Town"},
        "another column (target and source)",
    )
    b.chg(
        "add",
        L_INC,
        L_INC + '\ndf_imputed["Score"] = df_imputed["Score"].fillna(df_imputed["Score"].median())',
        {"columns": [AGE, CITY, INCOME, {"column": "Score", "strategy": "median"}]},
        "a column added",
    )
    b.chg("remove", L_CITY + "\n", "", {"columns": [AGE, INCOME]}, "a column removed")
    b.either("equivalent", 'fillna("unknown")', 'fillna(value="unknown")', {}, "value= keyword")
    b.either(
        "equivalent",
        L_AGE,
        'df_imputed["Age"] = df_imputed["Age"].fillna(df["Age"].median())',
        {},
        "the statistic taken from df: same value, columns being distinct",
    )
    b.either(
        "equivalent",
        L_CITY,
        'df_imputed.loc[:, "City"] = df_imputed["City"].fillna("unknown")',
        {},
        ".loc assignment",
    )
    b.either(
        "equivalent",
        L_AGE,
        'df_imputed["Age"] = df_imputed["Age"].fillna(df_imputed["Age"].median(skipna=True))',
        {},
        "skipna=True is the default",
    )
    b.rej(
        "trap",
        L_AGE,
        'df_imputed["Age"] = df_imputed["Age"].fillna(df_imputed["Income"].median())',
        "the statistic comes from another column",
    )
    b.rej(
        "trap",
        L_AGE,
        'df_imputed["Age"] = df_imputed["City"].fillna(df_imputed["Age"].median())',
        "the filled column is not the assigned one",
    )
    b.rej(
        "trap",
        L_AGE,
        'df_imputed["Age2"] = df_imputed["Age"].fillna(df_imputed["Age"].median())',
        "the result goes to a new column",
    )
    b.rej(
        "trap",
        L_AGE,
        'df["Age"] = df_imputed["Age"].fillna(df_imputed["Age"].median())',
        "the result is assigned to the input",
    )
    b.rej(
        "trap",
        L_AGE + "\n",
        L_AGE + "\n" + L_AGE.replace(".median()", ".mean()") + "\n",
        "a column filled twice",
    )
    b.rej(
        "option",
        'fillna(df_imputed["Age"].median())',
        'fillna(df_imputed["Age"].median(), limit=1)',
        "limit=",
    )
    b.rej("option", 'fillna(df_imputed["Age"].median())', 'fillna(method="ffill")', "forward fill")
    b.rej(
        "option",
        'df_imputed["Income"].mean()',
        'df_imputed["Income"].mean(skipna=False)',
        "skipna=False",
    )
    b.rej("option", 'df_imputed["Age"].median()', 'df_imputed["Age"].median() * 2', "an expression")
    b.rej(
        "option",
        L_AGE,
        L_AGE.replace(".fillna(", ".fillna(").replace("median())", "median()).astype(int)"),
        "a cast after the fill",
    )
    b.rej(
        "option",
        L_AGE,
        'df_imputed["Age"].fillna(df_imputed["Age"].median(), inplace=True)',
        "inplace",
    )
    b.rej("option", '"unknown"', "None", "None as the constant")
    b.rej("option", '"unknown"', "True", "a boolean constant")
    b.rej("option", '"unknown"', 'float("nan")', "NaN as the constant")
    b.rej("option", '"unknown"', "1 + 1", "an expression as the constant")
    b.rej(
        "structure", "df_imputed = df.copy()", "df_imputed = df", "no copy: the input is modified"
    )
    b.rej(
        "structure", "df_imputed = df.copy()", "df_imputed = df.copy(deep=False)", "a shallow copy"
    )
    b.rej("structure", "df_imputed = df.copy()\n", "", "no copy statement")
    b.rej("structure", "df_imputed = df.copy()", "df_imputed = other.copy()", "another input")
    b.rej(
        "structure",
        "df_imputed = df.copy()",
        "df_imputed = df.copy()\nprint(df_imputed.shape)",
        "an extra statement",
    )
    b.full(
        "structure",
        'out = df.copy()\nfor c in ["Age", "Income"]:\n    out[c] = out[c].fillna(out[c].median())',
        "reject",
        None,
        "a loop over the columns",
    )
    b.full(
        "structure",
        BASE.replace("df_imputed", "clean"),
        "reject",
        None,
        "the output variable renamed everywhere",
    )
    return b.finish()
