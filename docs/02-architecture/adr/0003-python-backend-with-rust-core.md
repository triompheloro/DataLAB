# ADR-0003 — Python backend with a Rust core

**Status:** Accepted

## Context

The project owner chose Python for the backend with Rust for performance-critical parts. Notebooks and machine learning are Python by nature. Three pieces are CPU-bound, must behave identically in the browser and on the server, and would be slow in Python or JavaScript: the expression language, the spreadsheet calculation engine, and CRDT synchronisation.

## Decision

Services are written in Python (FastAPI, Pydantic, SQLAlchemy). The expression language (`dl-expr`), spreadsheet engine (`dl-sheet`), document schemas (`dl-doc`) and the sync service (`dl-sync`) are written in Rust. Rust crates are exposed to Python through PyO3 and to the browser through WebAssembly. Rust is used only for these; everything else stays in Python.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Python only | Formula recalculation and expression checking would need a second implementation in TypeScript for the browser, with divergent results |
| Rust or Go for all services | Slower to develop, fewer contributors from the data community, no gain where time is spent in DuckDB anyway |

## Consequences

Two toolchains in continuous integration and three build targets for the core (native, Python extension, WebAssembly). One implementation of formula semantics guarantees `FR-EXPR-008`. Contributors to most features need only Python and TypeScript.
