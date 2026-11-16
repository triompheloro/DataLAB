# ADR-0008 — One Excel-like expression language, implemented in Rust, compiled to SQL

**Status:** Accepted

## Context

Sheet formulas, calculated columns, measures, filters and row-level security rules must use one language (`FR-EXPR-001`) and give identical results everywhere (`FR-EXPR-008`). Dataset-level expressions must run in the engine, not row by row (`FR-EXPR-006`).

## Decision

`dl-expr` implements the lexer, parser, type checker and function library. It has two back ends: a compiler to relational expressions consumed by the query planner, and a scalar evaluator for sheet cells. Each function is defined once with its type signature, its SQL translation and its scalar implementation, and a shared test table asserts that both back ends agree. Alternative languages (Python, SQL) per measure or calculated column are handled as described in [query-engine.md](../query-engine.md).

## Alternatives considered

| Alternative | Why not |
|---|---|
| Reimplement DAX compatibility | Very large semantics surface; fidelity risk; not requested |
| SQL as the only language | Fails the approachability principle (P4) |
| Evaluate everything in the scalar evaluator | Cannot meet performance targets on large data |

## Consequences

Functions whose Excel semantics cannot be expressed in SQL are available only in sheets and are marked so in the function browser. Python measures are slower and bounded. Spike S3 verifies filter-modification semantics.
