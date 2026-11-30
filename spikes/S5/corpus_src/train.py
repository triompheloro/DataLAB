# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: E501
# Justification: E501 - a corpus case is a code string kept whole, so that it reads as the edit it is
"""ml.train: split, train a model (Python, pandas and scikit-learn). 50 hand edits."""

from typing import Any

from .base import Builder

BASE = """from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import train_test_split

X = df[["Age", "Income"]]
y = df["Churn"]
X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42)
model = RandomForestClassifier(n_estimators=100, max_depth=5, random_state=42)
model.fit(X_train, y_train)"""

PARAMS = {
    "model": "random_forest_classifier",
    "features": ["Age", "Income"],
    "target": "Churn",
    "test_size": 0.2,
    "seed": 42,
    "hyperparams": {"n_estimators": 100, "max_depth": 5},
}
IMP_RF = "from sklearn.ensemble import RandomForestClassifier\n"
SPLIT = "X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42)"
MODEL = "model = RandomForestClassifier(n_estimators=100, max_depth=5, random_state=42)"
TAIL = "\nmodel.fit(X_train, y_train)"


def logistic(
    model_line: str, imp: str = "from sklearn.linear_model import LogisticRegression\n"
) -> str:
    return BASE.replace(IMP_RF, imp).replace(MODEL, model_line)


def build() -> list[dict[str, Any]]:
    b = Builder("ml.train", "python", {"input": "df", "output": "model"}, BASE, PARAMS)
    b.same("format", "\n\nX =", "\n\n\n\nX =", "several blank lines")
    b.same("format", "y = df", "y  =  df", "spaces around =")
    b.same(
        "format",
        SPLIT,
        "X_train, X_test, y_train, y_test = train_test_split(\n    X, y, test_size=0.2, random_state=42\n)",
        "the split call on three lines",
    )
    b.same(
        "format",
        MODEL,
        "model = RandomForestClassifier(\n    n_estimators=100,\n    max_depth=5,\n    random_state=42,\n)",
        "the model call with one argument per line",
    )
    b.same("format", TAIL, TAIL + ";", "trailing semicolon")
    b.same("comment", "\nX =", "\n# features\nX =", "comment above X")
    b.same("comment", MODEL, MODEL + "  # forest", "trailing comment")
    b.same("format", 'df[["Age", "Income"]]', "df[['Age', 'Income']]", "single quotes")
    b.same(
        "import",
        IMP_RF + "from sklearn.model_selection import train_test_split",
        "from sklearn.model_selection import train_test_split\n" + IMP_RF.strip(),
        "imports exchanged",
    )
    b.same(
        "kwargs",
        "n_estimators=100, max_depth=5, random_state=42",
        "random_state=42, max_depth=5, n_estimators=100",
        "keyword arguments reordered in the model call",
    )
    b.same(
        "kwargs",
        "test_size=0.2, random_state=42",
        "random_state=42, test_size=0.2",
        "keyword arguments reordered in the split call",
    )
    b.chg(
        "hyper",
        "n_estimators=100",
        "n_estimators=300",
        {"hyperparams.n_estimators": 300},
        "more trees",
    )
    b.chg("hyper", "max_depth=5", "max_depth=12", {"hyperparams.max_depth": 12}, "deeper trees")
    b.chg("split", "test_size=0.2", "test_size=0.25", {"test_size": 0.25}, "another test size")
    b.chg("split", "test_size=0.2", "test_size=.3", {"test_size": 0.3}, "test size written .3")
    b.full(
        "seed",
        BASE.replace("random_state=42", "random_state=7"),
        "match",
        {**PARAMS, "seed": 7},
        "another seed in both places",
    )
    b.rej(
        "seed",
        SPLIT,
        SPLIT.replace("random_state=42", "random_state=1"),
        "another seed in the split only",
    )
    b.rej(
        "seed",
        MODEL,
        MODEL.replace("random_state=42", "random_state=1"),
        "another seed in the model only",
    )
    b.rej("seed", MODEL, MODEL.replace(", random_state=42", ""), "no seed in the model")
    b.rej("seed", SPLIT, SPLIT.replace(", random_state=42", ""), "no seed in the split")
    b.rej(
        "seed",
        MODEL,
        MODEL.replace("random_state=42", "random_state=SEED"),
        "a variable as the seed",
    )
    b.chg(
        "columns",
        '[["Age", "Income"]]',
        '[["Age", "Income", "Tenure"]]',
        {"features": ["Age", "Income", "Tenure"]},
        "a feature added",
    )
    b.chg(
        "columns",
        '[["Age", "Income"]]',
        '[["Income", "Age"]]',
        {"features": ["Income", "Age"]},
        "features reordered",
    )
    b.chg("columns", 'df["Churn"]', 'df["Left"]', {"target": "Left"}, "another target")
    b.rej("columns", '[["Age", "Income"]]', '["Age"]', "a Series where a frame is required")
    b.rej("columns", 'df[["Age", "Income"]]', 'df.drop(columns=["Churn"])', "all other columns")
    b.rej("columns", 'y = df["Churn"]', 'y = df["Churn"].astype(int)', "a cast on the target")
    b.rej(
        "columns",
        'X = df[["Age", "Income"]]',
        'X = df[["Age", "Income"]].fillna(0)',
        "a transformation on X",
    )
    b.rej("columns", 'X = df[["Age", "Income"]]', 'X = other[["Age", "Income"]]', "another input")
    b.either(
        "equivalent",
        'X = df[["Age", "Income"]]',
        'X = df[["Age", "Income"]].copy()',
        {},
        "a copy of X",
    )
    b.full(
        "model",
        logistic("model = LogisticRegression(C=0.5, max_iter=500, random_state=42)"),
        "match",
        {**PARAMS, "model": "logistic_regression", "hyperparams": {"C": 0.5, "max_iter": 500}},
        "a logistic regression",
    )
    b.full(
        "model",
        logistic(
            "model = LinearRegression()", "from sklearn.linear_model import LinearRegression\n"
        ),
        "match",
        {**PARAMS, "model": "linear_regression", "hyperparams": {}},
        "a linear regression",
    )
    b.rej(
        "model",
        MODEL,
        MODEL.replace("RandomForestClassifier", "LogisticRegression"),
        "the class changed but not the import",
    )
    b.rej(
        "model",
        MODEL,
        MODEL.replace("RandomForestClassifier", "GradientBoostingClassifier"),
        "a class the step type does not have",
    )
    b.rej(
        "model",
        "n_estimators=100, max_depth=5,",
        "n_estimators=100, max_depth=5, min_samples_leaf=2,",
        "an extra hyperparameter",
    )
    b.rej("model", "max_depth=5", "max_depth=None", "no depth limit")
    b.rej("model", "max_depth=5", "max_depth=True", "a boolean as the depth")
    b.rej("model", "n_estimators=100", "n_estimators=100.0", "a float where an integer is required")
    b.rej("model", "n_estimators=100, ", "", "a hyperparameter missing")
    b.rej(
        "model",
        "RandomForestClassifier(n_estimators=100",
        "RandomForestClassifier(100",
        "a positional argument",
    )
    b.rej(
        "model",
        "from sklearn.ensemble import RandomForestClassifier",
        "from sklearn.ensemble import RandomForestClassifier as RFC",
        "an import alias that the call no longer uses",
    )
    b.rej(
        "model",
        "from sklearn.ensemble import RandomForestClassifier",
        "from mylib.ensemble import RandomForestClassifier",
        "the class imported from another module",
    )
    b.rej("split", "test_size=0.2", "test_size=20", "an integer test size")
    b.rej("split", SPLIT, SPLIT.replace("42)", "42, shuffle=False)"), "shuffle=False")
    b.rej("split", SPLIT, SPLIT.replace("42)", "42, stratify=y)"), "stratify")
    b.rej(
        "fit",
        "model.fit(X_train, y_train)",
        "model.fit(X_test, y_test)",
        "training on the test split",
    )
    b.rej("fit", "\nmodel.fit(X_train, y_train)", "", "no fit")
    b.rej(
        "fit",
        "model.fit(X_train, y_train)",
        "model.fit(X_train, y_train)\nprint(model.score(X_test, y_test))",
        "a statement added after the fit",
    )
    b.rej("fit", "model.fit(X_train, y_train)", "model.fit(X, y)", "fitting on all the data")
    b.rej(
        "fit",
        "\nmodel.fit(X_train, y_train)",
        "\nX_train = X_train.fillna(0)\nmodel.fit(X_train, y_train)",
        "a transformation of X_train before the fit",
    )
    return b.finish()
