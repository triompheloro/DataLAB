# WP-S1 — Spike: DuckDB at 100 million rows with 20 concurrent users

| | |
|---|---|
| Milestone | Spikes |
| Depends on | WP-M1-02 |
| Core area (tests first) | No — disposable code |
| Sensitive paths | Yes — may change ADR-0004 |

## Goal
Know, with measurements, whether one DuckDB-based query service on the reference server meets
the query targets on the reference dataset, before the query service is designed in detail.

## Requirements covered
None delivered. Verifies the feasibility of `NFR-PERF-003`, `-004`, `-006`, `-008`, `-013`.

## Read first
- [query-engine.md](../../02-architecture/query-engine.md) — all sections.
- [ADR-0004](../../02-architecture/adr/0004-duckdb-and-parquet.md).
- [nfr.md](../../01-requirements/nfr.md) — "Reference environment", "Performance".
- [architecture README](../../02-architecture/README.md) — "Technical risks to prototype first".
- [roadmap README](../README.md) — "Spikes".

## Scope
- A seeded generator of the reference dataset (100 million rows, 30 columns of mixed types),
  written to Parquet with the extract layout of query-engine.md. The generator is the one piece
  of this spike meant to be kept: it moves to `benchmarks/` when the spike is accepted.
- A load driver that plays, with 20 concurrent simulated users: aggregation queries grouped by up
  to three columns with filters; a dashboard page of 12 such queries; windowed row reads at
  random offsets; sort and filter on the full data.
- Measurements at the 95th percentile, with and without a result cache, and peak memory; behaviour
  when a query exceeds its memory budget.
- Variations that the architecture leaves open: row-group size and sort order of extracts, number
  of engine processes versus threads per process, memory limit per query.
- The report.

## Out of scope
- Row-level security rewriting and semantic planning (their cost is estimated, not measured).
- Any service interface.

## Allowed paths
`spikes/S1/`, `docs/02-architecture/spikes/S1.md`, `docs/07-roadmap/backlog.md` (status).

## Contracts
None.

## Acceptance criteria
1. The report gives, for each scenario, the 95th percentile on the stated hardware, the
   configuration used, and whether the target is met.
2. The report states the smallest dataset size at which each target stops being met if it is not
   met at 100 million rows.
3. The report recommends concrete values for the open variations, or says which remain open.
4. The verdict is one of *confirmed*, *confirmed with changes*, *refuted*; any change proposed to
   ADR-0004 or query-engine.md is written as a proposed diff in the report, not applied.
5. The generator produces identical files from the same seed.

## Tests expected
- A test that the generator is deterministic.
- No coverage requirement.

## Notes
- The targets apply to the reference server (16 cores, 64 GB, NVMe). The run must happen on
  hardware stated exactly in the report; if the reference server is not available, the report
  says so and scales its conclusions explicitly rather than claiming the targets.
- The reference dataset is never committed.
