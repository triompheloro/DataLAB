# ADR-0006 — React and TypeScript for the web application

**Status:** Accepted

## Context

The interface contains several complex editors (sheet, dashboard canvas, notebook) and must be accessible, translatable and consistent.

## Decision

React with TypeScript in strict mode, built with Vite. Charts: Apache ECharts behind DataLab's own chart specification. Code and expression editing: CodeMirror 6. Grids: a canvas-based virtualised grid in `packages/grid`, built on an open-source grid core if one passes the licence and performance checks, otherwise in-house. Server data is fetched and cached with a query library; document state lives in Yjs, not in a separate client store.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Vue, Svelte | Smaller choice of specialised components; less familiar to development agents |
| Monaco editor | Heavier, and harder to embed many instances (one per notebook cell) and to theme |
| Vega-Lite for charts | Elegant grammar, but slower on large mark counts and fewer built-in chart types of `FR-DASH-020` |
| A commercial grid or spreadsheet component | Licence incompatible with AGPL distribution, or key features behind a paid edition |

## Consequences

The chart specification isolates the application from the chart library. The grid is the largest frontend engineering risk and is scheduled early.
