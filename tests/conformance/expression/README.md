# Conformance corpus of the expression language

Data for the tests of `crates/dl-expr` and of its bindings (`crates/dl-py`, `packages/core-wasm`).

| File | Content |
|---|---|
| `grammar.json` | The grammar examples of [expression-language.md](../../../docs/05-api/expression-language.md) with their trees, and the malformed expressions with the position (in characters) of their first error |
| `typing.json` | One schema, and the cases of the type checker: the expression, its context and owner dataset, the type or the diagnostics expected |
| `reference.json` | The 200 expressions of the reference suite of spike S3 (commit `99bdf78`, `spikes/S3/reference.jsonl`), with their context and what the checker must say; the values the suite expects belong to the evaluation (WP-M2-06 and -07) and are not kept here |

Trees are written as s-expressions: `(+ 1 (* 2 3))`; a call `(SUM a b)`; an omitted argument `_`;
`(neg x)`, `(pos x)`, `(% x)`, `(group x)`; `(col "Dataset" "Field")` or `(col "Field")`;
`(name "N")`; `(cell A1)`, `(range A1 B2)`, `(cols A C)`, `(rows 1 3)`, `(ref "Sheet" target)`,
`(spill target)`; `(table "T" #Special @ "Field")`; `(array (1 2) (3 4))`. Strings are quoted with
`\"`, `\\` and `\n`.

`reference.json` marks five cases `deferred`: they need the model (relationships, measure
definitions) or a decision that milestone M3 takes (S3 questions G5, G11, G14), and each says which.
