# dl-expr

The expression language of DataLab ([specification](../../docs/05-api/expression-language.md),
[ADR-0008](../../docs/02-architecture/adr/0008-expression-language.md)): lexer, parser, types,
type checker and the signature table of the function library. The same code runs in the browser
(`dl-wasm`, `packages/core-wasm`) and on the server (`dl-py`, the Python module `datalab_core`).
It has no clock, file or network access. Evaluation and the SQL compiler are other work packages
(WP-M2-06 and -07).

## Rust interface

| Function | Gives |
|---|---|
| `parse(text)` | `Parsed` (the tree, the text rebuilt from the tokens, the canonical text), or the first `Diagnostic` |
| `check(&parsed, &schema, context)` | `Checked`: the type and every `Diagnostic`, sorted by position |
| `functions()`, `function(name)` | The signature table, from `src/functions.table` |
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

## Fuzzing and the long run

`tests/fuzz.rs` replays the whole corpus, its prefixes and suffixes, hostile shapes and generated
input through `fuzz::parse_and_check`, with a fixed budget. `just test-fuzz` (200,000 cases, `PROPTEST_CASES` sets the
budget) is the long run of the nightly; there is no cargo-fuzz directory.
