# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: E501
# Justification: E501 - a corpus case is a code string kept whole, so that it reads as the edit it is
# ruff: noqa: S101
# Justification: S101 - the builder checks the corpus (counts, unique replacements) with assert; this is throwaway spike code
"""The hand-edit corpus of spike S5: the contract every case is written against, and the builder.

This file, and the case files next to it, were written BEFORE any generator or matcher. The
expected outcomes below come from the labelling policy, not from running anything.

Labelling policy
----------------
A case is code a user could have typed after opening the code view of a graphical step. Its
expected outcome is one of:

  match   the code is, up to formatting, comments, keyword case, redundant parentheses,
          commutative reordering, alias renaming and changed constants, an instance of the step
          type's pattern. `params` are the parameters the form must show.
  reject  the code does something the parameters of the step type cannot describe (an extra
          clause, a different expression, a different input, invalid code). The step must become
          a code step.
  either  the code is an equivalent rewrite that lies outside the generated grammar. Rejecting
          it is correct. Accepting it is correct only with exactly `params`.

Anything else (accepting a `reject` case, or accepting with other parameters) is a wrong
acceptance: the form would show something the code does not do.

Parameter schemas (`params` of the six step types)
--------------------------------------------------
rows.filter (SQL)      {"condition": C}; C is a leaf {"field","op","value"} with op in
                       eq ne gt ge lt le in (value: int | float | str, a non-empty list for in),
                       {"field","op": "is_null" | "not_null"}, or {"all": [C, ...]} /
                       {"any": [C, ...]} with at least two children, no direct child group of the
                       same kind (a nested group of the same kind is flattened).
reshape.group (SQL)    {"by": [col, ...], "aggs": [{"column": col | null, "func", "as"}, ...]};
                       func in sum avg min max count count_distinct; column null only for count
                       (COUNT(*)); at least one of each list; aliases unique.
combine.join (SQL)     {"kind": inner | left | right | full, "keys": [{"left","right"}, ...],
                       "bring": [col, ...]}: the left input is brought whole (l.*), the listed
                       columns of the right input follow. Inputs are named by the context.
reshape.pivot (SQL)    {"index": [col, ...], "column": col, "values": [int | str, ...],
                       "value_column": col, "agg": sum avg min max count}: one output column per
                       value, named after the value, aggregated with conditional aggregation.
ml.impute (pandas)     {"columns": [{"column", "strategy": mean | median | mode | constant,
                       "value": int | float | str (constant only)}, ...]}; a column appears once.
ml.train (pandas)      {"model": linear_regression | logistic_regression |
                       random_forest_classifier, "features": [col, ...], "target": col,
                       "test_size": float in (0, 1), "seed": int, "hyperparams": {...}}; the seed
                       feeds both the split and the model (no seed on linear_regression's model);
                       hyperparams: linear {}, logistic {"C": float, "max_iter": int},
                       random forest {"n_estimators": int, "max_depth": int}.

The context of a case (names of the inputs, name of the output) is stored with it. A SQL input is
written `{input}` when the step has one input and `{name}` when it has several.

The base code of each type is written out in its case file; it is the canonical generated form
(2-space continuation indent, upper-case SQL keywords, double-quoted names).
"""

import copy
import json
from dataclasses import dataclass, field
from typing import Any

PER_TYPE = 50


def update(params: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    """A deep copy of params with dotted paths set ("condition.all.0.value")."""
    out = copy.deepcopy(params)
    for path, value in changes.items():
        keys = path.split(".")
        node: Any = out
        for key in keys[:-1]:
            node = node[int(key)] if isinstance(node, list) else node[key]
        last = keys[-1]
        if isinstance(node, list):
            node[int(last)] = value
        else:
            node[last] = value
    return out


@dataclass
class Builder:
    type: str
    language: str
    context: dict[str, Any]
    base_code: str
    base_params: dict[str, Any]
    cases: list[dict[str, Any]] = field(default_factory=list)

    def _add(self, category: str, code: str, outcome: str, params: Any, why: str) -> None:
        if outcome == "reject":
            assert params is None
        else:
            assert params is not None
        number = len(self.cases) + 1
        self.cases.append(
            {
                "id": f"{self.type}-{number:02d}",
                "type": self.type,
                "context": self.context,
                "category": category,
                "code": code,
                "expected": outcome,
                "params": params,
                "why": why,
            }
        )

    def _code(self, old: str, new: str) -> str:
        assert self.base_code.count(old) == 1, (self.type, old)
        return self.base_code.replace(old, new)

    def same(self, category: str, old: str, new: str, why: str) -> None:
        self._add(category, self._code(old, new), "match", self.base_params, why)

    def same_all(self, category: str, old: str, new: str, why: str) -> None:
        """Like same, but replaces every occurrence of old."""
        assert old in self.base_code
        self._add(category, self.base_code.replace(old, new), "match", self.base_params, why)

    def chg(self, category: str, old: str, new: str, changes: dict[str, Any], why: str) -> None:
        params = update(self.base_params, changes)
        self._add(category, self._code(old, new), "match", params, why)

    def rej(self, category: str, old: str, new: str, why: str) -> None:
        self._add(category, self._code(old, new), "reject", None, why)

    def either(self, category: str, old: str, new: str, changes: dict[str, Any], why: str) -> None:
        params = update(self.base_params, changes)
        self._add(category, self._code(old, new), "either", params, why)

    def full(self, category: str, code: str, outcome: str, params: Any, why: str) -> None:
        self._add(category, code, outcome, params, why)

    def finish(self) -> list[dict[str, Any]]:
        assert len(self.cases) == PER_TYPE, (self.type, len(self.cases))
        assert len({c["code"] for c in self.cases}) == PER_TYPE, (self.type, "duplicate code")
        assert all(c["code"] != self.base_code for c in self.cases), self.type
        return self.cases


def dumps(case: dict[str, Any]) -> str:
    return json.dumps(case, ensure_ascii=False, sort_keys=True)
