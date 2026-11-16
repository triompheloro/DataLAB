# WP-S3 — Spike: expression language to SQL, including filter modification

| | |
|---|---|
| Milestone | Spikes |
| Depends on | WP-M1-02 |
| Core area (tests first) | Yes — the reference suite is written first and is kept |
| Sensitive paths | Yes — may change ADR-0008 |

## Goal
Know whether the Excel-like language, with measures, filter modification and period comparison as
specified, compiles to SQL that the analytical engine answers correctly, and find the cases where
the specification is ambiguous before 214 functions are built on it.

## Requirements covered
None delivered. Verifies the feasibility of `FR-EXPR-005`, `-006`, `-008`.

## Read first
- [expression-language.md](../../05-api/expression-language.md) — all sections, especially
  "Filter modification and periods" and "Differences from Excel".
- [query-engine.md](../../02-architecture/query-engine.md) — "Query path", "Expression language".
- [data-queries.md](../../05-api/data-queries.md) — "Semantic query".
- [ADR-0008](../../02-architecture/adr/0008-expression-language.md).
- [test-strategy.md](../../06-quality/test-strategy.md) — "Test data" (fixed sample model).
- [roadmap README](../README.md) — "Spikes".

## Scope
- The fixed sample model of test-strategy.md (`Sales`, `Customers`, `Products`, `Calendar`) as
  small data files with known totals. It is kept: it moves to the shared test fixtures.
- A reference suite of 200 expressions with hand-computed expected results, as a data file:
  row-context expressions, aggregations, measures referencing measures, every `CALCULATE`
  modifier of the specification, period functions, combinations with visual filters and with a
  row-level security filter, empty and error cases. It is kept.
- A throwaway compiler for the subset of the grammar the suite needs, producing SQL for the
  engine, and a runner comparing results with the expected ones.
- A list of every point where the specification did not determine the expected result.
- The report.

## Out of scope
- The production parser and function library (WP-M2-05 to -07, WP-M3-03, -04).
- Cell context (sheets).
- Python and SQL alternatives for measures.

## Allowed paths
`spikes/S3/`, `docs/02-architecture/spikes/S3.md`, `docs/07-roadmap/backlog.md` (status).

## Contracts
None introduced. Ambiguities found are raised as specification questions against
expression-language.md.

## Acceptance criteria
1. The reference suite holds 200 expressions, each with its context, expected result and the
   reasoning for the expected value where it is not obvious.
2. The report gives the number of expressions whose compiled SQL returns the expected result,
   and analyses every failure: compiler limitation, engine limitation, or specification gap.
3. The row-level security cases show that no formula in the suite can widen the secured rows.
4. Every specification gap is filed as a `spec-question` issue and listed in the report.
5. The verdict states whether the compile-to-SQL design holds, and at what cost in generated
   query complexity (measured on the sample model and, for ten representative measures, on the
   generated dataset of WP-S1 if available).

## Tests expected
- The reference suite itself, runnable with one command; citing `FR-EXPR-005`, `-006`.

## Notes
- Expected values are computed by hand or with an independent tool, never with the spike's own
  compiler.
