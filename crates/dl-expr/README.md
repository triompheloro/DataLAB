# dl-expr

The expression language of DataLab ([specification](../../docs/05-api/expression-language.md),
[ADR-0008](../../docs/02-architecture/adr/0008-expression-language.md)): lexer, parser, types,
type checker and the signature table of the function library. The same code runs in the browser
(`dl-wasm`, `packages/core-wasm`) and on the server (`dl-py`, the Python module `datalab_core`).
It has no clock, file or network access. The compiler of the row context (WP-M2-06, and the text,
date and time functions of WP-M2-07) is here; the scalar evaluator (sheets) is another work package.

## Rust interface

| Function | Gives |
|---|---|
| `parse(text)` | `Parsed` (the tree, the text rebuilt from the tokens, the canonical text), or the first `Diagnostic` |
| `check(&parsed, &schema, context)` | `Checked`: the type and every `Diagnostic`, sorted by position |
| `functions()`, `function(name)` | The signature table, from `src/functions.table` |
| `compile(&parsed, &schema, Context::Row)` | `Compiled`: the plan expression and its type, or the diagnostics of the checker (nothing is compiled then), or one `not_compiled` |
| `fuzz::parse_and_check(bytes)` | The fuzz target |

A `Diagnostic` has a stable `code` (`Code::as_str`), a `span` counted in characters (not bytes, not
UTF-16 units), and `params`: `function`, `column`, `dataset`, `name`, `suggestion` (a close name,
when one exists), `argument` (from 1), `expected`, `found`, `operator`, `min`, `max`, `got`.
`Display` is an English rendering for logs and tests; what a person sees is the translation of the
code with its parameters.

Limits: a text of at most 100,000 characters (`too_long`), nested at most 64 levels (`too_deep`),
`CALCULATE` at most 8 deep (`calculate_too_deep`).

## Bindings

Both bindings return JSON text with sorted keys, written by one file,
`crates/dl-py/src/shared_expr.rs`, which the WebAssembly crate includes; the three runtimes give
the same text, which `crates/dl-py/tests/fixtures/expression_parity.json` pins
(`DL_UPDATE_FIXTURES=1 cargo test -p dl-py` rewrites it).

| Python (`datalab_core`) | TypeScript (`@datalab/core-wasm`) | Gives |
|---|---|---|
| `parse_expression(text)` | `parseExpression(text)` | `{ok, tree, canonical, sexp, has_equals}` or `{ok: false, error}` |
| `check_expression(text, schema, context, owner=None)` | `checkExpression(text, schema, context, owner?)` | `{type, diagnostics}`; `type` is null when the text does not parse |
| `function_signatures()` | `functionSignatures()` | One entry per function: parameters, arity, result rule, availability |

`schema` is `{datasets: [{name, columns: [{name, type}]}], measures: [{name, type}], names:
[{name, type}]}` (JSON text in Python, an object in TypeScript); `context` is `cell`, `row` or
`aggregate`; `owner` is the dataset that owns the expression.

## The compiler

`compile` turns an expression the checker accepted, in a row context, into a `PlanExpr`: a tree of
literals, column names and calls of a closed list of operations, with the result type of each and
the conversions of the language written out (`convert`). It is data, not SQL; the operations and
their meaning (empty, failures counted as warnings, rounding) are in
`services/query/datalab_query/planner/README.md`, and the query service generates the engine
expressions from them. The checker's type of every node is the one the compiler uses.

A constant pattern or format that cannot be applied is an error with its position
(`invalid_pattern`, `invalid_format`: parameters `function`, `argument`, `reason` and `offset` in
characters), found by `pattern.rs` (a validator of the RE2 syntax that never accepts more than the
engine does, tested against it) and `format.rs` (the formats of `TEXT` and of the reading of dates).
The plan carries the checked specification of a format, never its text.

`not_compiled` (parameters `function` or `operator`, and `reason`) is a well-typed expression
this version does not generate: a pattern, a replacement, a format, a group or the decimals of
`FIXED` that is not written in the expression (`not_constant`), the holidays of `NETWORKDAYS` and
`WORKDAY` (`holidays`), `TEXT` of a text or a boolean, a format or a zone for a value that is not
text, dates in arithmetic,
a division of two decimals, `MROUND`, `CEILING`, `FLOOR`, `EVEN`, `ODD` and `CLAMP` of decimals,
a context other than the row, an expression above `MAX_PLAN_NODES` (20,000), `MAX_CALL_ARGS` (256)
or `MAX_PLAN_DEPTH` (200).

The Python module gives it as `compile_expression(text, schema, owner=None)`, JSON text:
`{"ok": true, "type": …, "plan": …}` or `{"ok": false, "diagnostics": […]}`. It is not in the
WebAssembly build: the browser evaluates sheets.

## Fuzzing and the long run

`tests/fuzz.rs` replays the whole corpus, its prefixes and suffixes, hostile shapes and generated
input through `fuzz::parse_and_check`, with a fixed budget. `just test-fuzz` (200,000 cases, `PROPTEST_CASES` sets the
budget) is the long run of the nightly; there is no cargo-fuzz directory.
