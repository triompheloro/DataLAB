# SPDX-License-Identifier: AGPL-3.0-or-later
# Justification: C901 - a matcher is one walk over the shapes of its step type's grammar
"""Fixture step types for Python (pandas), the contract of the Python target for the tests of the
engine and of the kit: the imputation of missing values and the training of a model, as the S5
spike covered them. Test material only; the real notebook and pipeline types are the notebook
milestone's. Code is parsed here, never run."""

import ast
from collections.abc import Mapping, Sequence
from typing import Any, Final

from datalab_query.codegen import pykit
from datalab_query.codegen.context import Context
from datalab_query.codegen.errors import refuse
from datalab_query.planner.plan import PlanNode
from datalab_query.planner.steptypes import PlanContext, Problem, StepType

SCHEMA: Final = "https://json-schema.org/draft/2020-12/schema"
NAME: Final = {"type": "string", "minLength": 1, "maxLength": 1000}
SCALAR: Final = {"type": ["integer", "number", "string"], "maxLength": 1000}

# --- fixture.impute ---------------------------------------------------------------------------

IMPUTE_SCHEMA: Final[dict[str, Any]] = {
    "$schema": SCHEMA,
    "type": "object",
    "properties": {
        "columns": {
            "type": "array",
            "minItems": 1,
            "maxItems": 100,
            "items": {
                "type": "object",
                "properties": {
                    "column": NAME,
                    "strategy": {"enum": ["mean", "median", "mode", "constant"]},
                    "value": SCALAR,
                },
                "required": ["column", "strategy"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["columns"],
    "additionalProperties": False,
}


def impute_validate(params: Mapping[str, Any]) -> list[Problem]:
    found: list[Problem] = []
    names = [c["column"] for c in params["columns"]]
    if len(set(names)) != len(names):
        found.append(Problem("/params/columns", "not_distinct"))
    for index, spec in enumerate(params["columns"]):
        constant = spec["strategy"] == "constant"
        if constant and "value" not in spec:
            found.append(Problem(f"/params/columns/{index}/value", "missing"))
        elif not constant and "value" in spec:
            found.append(Problem(f"/params/columns/{index}/value", "not_allowed"))
        elif constant and type(spec["value"]) not in (int, float, str):
            found.append(Problem(f"/params/columns/{index}/value", "wrong_type"))
    return found


def impute_generate(params: Mapping[str, Any], context: Context) -> str:
    out = context.output
    lines = [f"{out} = {context.names[0]}.copy()"]
    for spec in params["columns"]:
        col = f"{out}[{pykit.string(spec['column'])}]"
        strategy = spec["strategy"]
        if strategy == "constant":
            fill = pykit.value(spec["value"])
        elif strategy == "mode":
            fill = f"{col}.mode()[0]"
        else:
            fill = f"{col}.{strategy}()"
        lines.append(f"{col} = {col}.fillna({fill})")
    return "\n".join(lines)


def _subscript_column(node: ast.expr, frame: str) -> str:
    if not (isinstance(node, ast.Subscript) and pykit.name_is(node.value, frame)):
        raise refuse("not_a_column")
    return pykit.constant_text(node.slice)


def _method_call(node: ast.expr, method: str) -> ast.expr:
    if not (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == method
        and not node.args
        and not node.keywords
    ):
        raise refuse("unexpected_call")
    return node.func.value


def _fill(node: ast.expr, out: str, col: str) -> dict[str, Any]:
    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
        if node.slice.value != 0:
            raise refuse("not_the_first_mode")
        receiver, strategy = _method_call(node.value, "mode"), "mode"
    elif (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in ("mean", "median")
    ):
        receiver, strategy = _method_call(node, node.func.attr), node.func.attr
    else:
        return {"column": col, "strategy": "constant", "value": _scalar(node)}
    if _subscript_column(receiver, out) != col:
        raise refuse("statistic_of_another_column")
    return {"column": col, "strategy": strategy}


def _scalar(node: ast.expr) -> int | float | str:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return pykit.constant_number(node)


def _impute_statement(stmt: ast.stmt, out: str) -> dict[str, Any]:
    if not (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1):
        raise refuse("not_an_assignment")
    col = _subscript_column(stmt.targets[0], out)
    call = stmt.value
    if not (
        isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and call.func.attr == "fillna"
        and len(call.args) == 1
        and not call.keywords
    ):
        raise refuse("not_fillna")
    if _subscript_column(call.func.value, out) != col:
        raise refuse("fills_another_column")
    return _fill(call.args[0], out, col)


def impute_match(code: str, context: Context) -> dict[str, Any]:
    body = pykit.parse_module(code)
    out, source = context.output or "", context.names[0]
    head = body[0] if body else None
    if not (
        isinstance(head, ast.Assign)
        and len(head.targets) == 1
        and pykit.name_is(head.targets[0], out)
    ):
        raise refuse("no_copy")
    if not pykit.name_is(_method_call(head.value, "copy"), source):
        raise refuse("copy_of_another_input")
    columns = [_impute_statement(s, out) for s in body[1:]]
    if not columns:
        raise refuse("no_column")
    return {"columns": columns}


# --- fixture.train ----------------------------------------------------------------------------

MODELS: Final = {
    "linear_regression": ("sklearn.linear_model", "LinearRegression", (), False),
    "logistic_regression": ("sklearn.linear_model", "LogisticRegression", ("C", "max_iter"), True),
    "random_forest_classifier": (
        "sklearn.ensemble",
        "RandomForestClassifier",
        ("n_estimators", "max_depth"),
        True,
    ),
}
HYPER_TYPES: Final = {"C": float, "max_iter": int, "n_estimators": int, "max_depth": int}
TRAIN_SCHEMA: Final[dict[str, Any]] = {
    "$schema": SCHEMA,
    "type": "object",
    "properties": {
        "model": {"enum": list(MODELS)},
        "features": {"type": "array", "minItems": 1, "maxItems": 100, "items": NAME},
        "target": NAME,
        "test_size": {"type": "number", "exclusiveMinimum": 0, "exclusiveMaximum": 1},
        "seed": {"type": "integer", "minimum": 0, "maximum": 2**31 - 1},
        "hyperparams": {
            "type": "object",
            "properties": {
                "C": {"type": "number", "exclusiveMinimum": 0},
                "max_iter": {"type": "integer", "minimum": 1},
                "n_estimators": {"type": "integer", "minimum": 1},
                "max_depth": {"type": "integer", "minimum": 1},
            },
            "additionalProperties": False,
        },
    },
    "required": ["model", "features", "target", "test_size", "seed", "hyperparams"],
    "additionalProperties": False,
}


def train_validate(params: Mapping[str, Any]) -> list[Problem]:
    found: list[Problem] = []
    if len(set(params["features"])) != len(params["features"]):
        found.append(Problem("/params/features", "not_distinct"))
    names = MODELS[params["model"]][2]
    hyper = params["hyperparams"]
    if set(hyper) != set(names):
        found.append(Problem("/params/hyperparams", "invalid_combination"))
    elif any(type(hyper[k]) is not HYPER_TYPES[k] for k in names):
        found.append(Problem("/params/hyperparams", "wrong_type"))
    if type(params["test_size"]) is not float:
        found.append(Problem("/params/test_size", "wrong_type"))
    return found


def train_generate(params: Mapping[str, Any], context: Context) -> str:
    module, cls, names, seeded = MODELS[params["model"]]
    frame = context.names[0]
    args = [f"{n}={params['hyperparams'][n]!r}" for n in names]
    if seeded:
        args.append(f"random_state={params['seed']!r}")
    features = ", ".join(pykit.string(c) for c in params["features"])
    return (
        f"from {module} import {cls}\n"
        "from sklearn.model_selection import train_test_split\n\n"
        f"X = {frame}[[{features}]]\n"
        f"y = {frame}[{pykit.string(params['target'])}]\n"
        "X_train, X_test, y_train, y_test = train_test_split("
        f"X, y, test_size={params['test_size']!r}, random_state={params['seed']!r})\n"
        f"model = {cls}({', '.join(args)})\n"
        "model.fit(X_train, y_train)"
    )


def _import_pairs(stmts: list[ast.stmt]) -> set[tuple[str, str]]:
    pairs = set()
    for stmt in stmts:
        if not isinstance(stmt, ast.ImportFrom) or stmt.level or len(stmt.names) != 1:
            raise refuse("not_a_plain_import")
        alias = stmt.names[0]
        if alias.asname is not None or stmt.module is None:
            raise refuse("import_alias")
        pairs.add((stmt.module, alias.name))
    return pairs


def _assigned(stmt: ast.stmt, name: str) -> ast.expr:
    if not (
        isinstance(stmt, ast.Assign)
        and len(stmt.targets) == 1
        and pykit.name_is(stmt.targets[0], name)
    ):
        raise refuse("unexpected_statement")
    return stmt.value


def _features(stmts: list[ast.stmt], frame: str) -> tuple[list[str], str]:
    x = _assigned(stmts[0], "X")
    if not (
        isinstance(x, ast.Subscript)
        and pykit.name_is(x.value, frame)
        and isinstance(x.slice, ast.List)
    ):
        raise refuse("unexpected_statement")
    features = [pykit.constant_text(e) for e in x.slice.elts]
    return features, _subscript_column(_assigned(stmts[1], "y"), frame)


def _typed(value: Any, kind: type) -> Any:
    if type(value) is not kind:
        raise refuse("wrong_type")
    return value


def _split(stmt: ast.stmt) -> tuple[float, int]:
    target = stmt.targets[0] if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 else None
    names = ["X_train", "X_test", "y_train", "y_test"]
    if not (
        isinstance(target, ast.Tuple) and [getattr(e, "id", None) for e in target.elts] == names
    ):
        raise refuse("unexpected_statement")
    call = stmt.value  # type: ignore[attr-defined]
    if not (isinstance(call, ast.Call) and pykit.name_is(call.func, "train_test_split")):
        raise refuse("unexpected_statement")
    if len(call.args) != 2 or not (
        pykit.name_is(call.args[0], "X") and pykit.name_is(call.args[1], "y")
    ):
        raise refuse("unexpected_arguments")
    values = pykit.call_arguments(
        call, {"test_size": pykit.constant_number, "random_state": pykit.constant_number}, 2
    )
    return _typed(values["test_size"], float), _typed(values["random_state"], int)


def train_match(code: str, context: Context) -> dict[str, Any]:
    body = pykit.parse_module(code)
    if len(body) != 7:
        raise refuse("unexpected_statement")
    pairs = _import_pairs(body[:2])
    split_import = ("sklearn.model_selection", "train_test_split")
    classes = {(m, c): name for name, (m, c, _, _) in MODELS.items()}
    models = [p for p in pairs if p != split_import]
    if split_import not in pairs or len(models) != 1 or models[0] not in classes:
        raise refuse("unexpected_import")
    name = classes[models[0]]
    _, cls, hyper_names, seeded = MODELS[name]
    features, target = _features(body[2:4], context.names[0])
    test_size, seed = _split(body[4])
    call = _assigned(body[5], "model")
    if not (isinstance(call, ast.Call) and pykit.name_is(call.func, cls)):
        raise refuse("unexpected_statement")
    readers = {
        n: pykit.constant_number for n in (*hyper_names, *(("random_state",) if seeded else ()))
    }
    values = pykit.call_arguments(call, readers)
    if seeded and _typed(values.pop("random_state"), int) != seed:
        raise refuse("another_seed")
    fit = ast.parse("model.fit(X_train, y_train)").body[0]
    if ast.dump(body[6]) != ast.dump(fit):
        raise refuse("unexpected_statement")
    hyper = {k: _typed(v, HYPER_TYPES[k]) for k, v in values.items()}
    return {
        "model": name,
        "features": features,
        "target": target,
        "test_size": test_size,
        "seed": seed,
        "hyperparams": hyper,
    }


def _no_plan(
    params: Mapping[str, Any], inputs: Sequence[PlanNode], context: PlanContext
) -> PlanNode:
    raise NotImplementedError("a Python step has no plan")


def _type(
    name: str, schema: dict[str, Any], validate: Any, generate: Any, matcher: Any
) -> StepType:
    return StepType(
        type=name,
        version=1,
        language="python",
        targets=("notebook",),
        category="fixture",
        params_schema=schema,
        form=(),
        requirements=("FR-CODE-001", "FR-CODE-005"),
        validate=validate,
        plan=_no_plan,
        generators={"notebook": generate},
        matchers={"notebook": matcher},
    )


IMPUTE = _type("fixture.impute", IMPUTE_SCHEMA, impute_validate, impute_generate, impute_match)
TRAIN = _type("fixture.train", TRAIN_SCHEMA, train_validate, train_generate, train_match)
PYTHON_TYPES: Final = (IMPUTE, TRAIN)
