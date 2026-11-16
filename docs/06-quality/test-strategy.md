# Test strategy

## Kinds of tests

| Kind | Proves | Where | Tools | Runs |
|---|---|---|---|---|
| Unit | One function or class behaves as specified | Beside the code: `tests/` in each Python package, `*.test.ts` beside each TypeScript file, `#[cfg(test)]` and `tests/` in each crate | pytest, Vitest, cargo test | Every change, under 5 minutes in total |
| Property | A rule holds for generated inputs (round trips, invariants) | Same places | Hypothesis, fast-check, proptest | Every change, with a fixed budget; longer nightly |
| Component | A user-interface component renders, reacts and is accessible | `packages/ui`, `apps/web` | Vitest with a browser-like environment, Testing Library, axe | Every change |
| Contract | A service honours its interface: OpenAPI, query schemas, sandbox listener, both transports of the Python library | `services/*/tests/contract`, `packages/client-python/tests` | pytest, schema validators | Every change |
| Integration | Several services work together with real PostgreSQL, Valkey, DuckDB and the identity server | `tests/integration` | pytest, containers started by the test session | Every change |
| Security | The controls of [docs/04-security](../04-security/README.md) hold | `tests/security` | pytest; sandbox checks run inside real sandboxes | Every change; sandbox escape set nightly and before release |
| End-to-end | A user story works through the real interface | `tests/e2e`, one file per user story (`US-001`…) | Playwright, on Chromium, Firefox and WebKit | Every change on Chromium for the stories touched; all stories and browsers nightly and before release |
| Performance | The `NFR-PERF` targets are met | `benchmarks/` | Data generator, load driver, fixed report format | Nightly on a smaller dataset; full reference dataset before release (`NFR-PERF-015`) |
| Upgrade and restore | A previous release upgrades; a backup restores (`NFR-REL-004`, `-006`) | `tests/operations` | The `datalab` operator tool against containers | Nightly and before release |
| Fuzz | Parsers do not crash or misjudge hostile input | `fuzz/` in crates and services | cargo-fuzz, Atheris | Continuously on a schedule; a corpus replay on every change |

The pyramid is deliberately bottom-heavy: most behaviour is proven by unit and property tests in
seconds; end-to-end tests prove that the pieces are wired, one path per acceptance criterion.

## Tests first: the core

For the areas below, a work package is delivered in two visible steps: the tests are written and
shown to fail for the right reason; then the code makes them pass. The reviewer checks the order
from the commit history.

| Core area | Path | Why | What "tests first" means here |
|---|---|---|---|
| Expression language | `crates/dl-expr` | A wrong function gives wrong numbers everywhere | Rows are added to the shared test table (arguments → expected result, Excel's result where one exists) before the function is implemented; both back ends must agree |
| Sheet engine | `crates/dl-sheet` | Same, plus recalculation order | Recalculation scenarios with expected values; `.xlsx` fixtures with expected cells |
| Query planner and security rewriter | `services/query/…/planner`, `security` | A wrong plan gives wrong numbers; a missed scan leaks rows | Plan cases with expected rows on a fixed dataset; property "every secured scan is filtered" |
| User SQL guard | `services/query/…/guard` | A bypass reaches files or other data | Lists of statements that must be rejected and must be accepted, extended before any change |
| Step types | `steps/` | Generated code must equal the form | Round-trip property and SQL-versus-Python equivalence written with the schema, before the generators |
| Authorisation | `services/api/…/authz` | A wrong decision leaks or blocks | The decision table for the new action is added to the authorisation matrix before the endpoint exists |
| Authentication, tokens, cryptography | `services/api/…/auth`, `common/crypto` | Compromise of accounts or secrets | Token and envelope cases, including every rejection case |
| Audit | `services/api/…/audit` | Evidence | Expected event per action; tamper cases |
| Sandbox and launcher | `services/launcher`, `images/` | Escape | The hardening checklist item is written as a failing check first |
| Document schemas and file format | `crates/dl-doc` | Data loss, broken imports | Round-trip and migration fixtures first |
| Sync service | `crates/dl-sync` | Lost edits | Convergence scenarios with concurrent clients |

Elsewhere (interface, catalogue, administration, jobs), tests are written with the code in the
same work package. In every case the work package is not done without them.

## Coverage

| Measure | Threshold | Scope |
|---|---|---|
| Line coverage | 80% per package, never lower than the main branch's current value minus 0.5 points | All Python, TypeScript and Rust code (`NFR-MNT-002`) |
| Line and branch coverage | 95% | The core areas above |
| Requirement coverage | 100% of R1 requirements of the milestones delivered so far | Report from `tools/` listing each identifier and its tests |
| Mutation testing | Informative score, reviewed each milestone; surviving mutants in core areas are examined | Core areas, nightly |

Coverage is a floor, not a goal: a test without a meaningful assertion is rejected in review.

## Citing requirements

Every test that verifies a requirement, a threat or a user story carries its identifier:

- Python: a marker, `@pytest.mark.req("FR-PREP-041")`.
- TypeScript: in the test title, `it("filters rows [FR-PREP-041]", …)`.
- Rust: an attribute or the test name suffix, documented in [conventions.md](conventions.md).
- End-to-end: the file is the user story; each acceptance criterion is one named test.

`just coverage-requirements` produces `requirements-coverage.md`: per identifier, the tests that
cite it and their last result. It fails when an R1 requirement assigned to a completed work
package has no passing test. This report is the input of the traceability matrix of the backlog
phase.

## Test data

| Data | Rule |
|---|---|
| Fixed sample model | A small retail model (`Sales`, `Customers`, `Products`, `Calendar`, a few thousand rows) with known totals, used by examples in the documentation, unit and integration tests. Stored as files in the repository; changing it requires updating expected values |
| Generated reference dataset | 100 million rows, 30 columns, produced by a seeded generator in `benchmarks/` — never stored |
| Awkward files | A corpus of CSV, Excel and JSON files with the usual traps: encodings, delimiters, mixed types, huge cells, formula injection, archive bombs |
| Excel conformance | Expected function results are recorded in fixture files with the Excel version that produced them; the fixtures are data, no Excel is needed to run tests |
| Personal data | None. All names and emails in fixtures are invented, on reserved domains |
| Time | Tests never read the real clock or sleep; a controllable clock is injected. Time zones and daylight-saving cases are explicit |
| Randomness | Seeded; a failing property test prints its seed and shrunk case, which is added as a fixed regression case |
| Isolation | Each test creates what it needs in its own workspace and database schema; tests run in parallel and in any order |

## Flaky tests

A test that fails without a code change is a defect. It is quarantined within one day (still run,
not blocking, tracked by an issue), fixed or deleted within two weeks. Retries are allowed only in
end-to-end tests, at most once, and every retry is reported; a test that needs its retry more than
1% of the time is treated as flaky.

## End-to-end tests

- One file per user story of [user-stories.md](../01-requirements/user-stories.md); one test per
  acceptance criterion, named after it (`NFR-MNT-003`).
- Tests act as a user would: by role and visible label, never by internal selectors.
- Each runs against a full stack started by the test session, with the bundled identity server.
- Simultaneous editing is tested with two browser contexts in one test.
- Screens are checked for accessibility violations at the end of each story.
- Visual regression: screenshots of the components gallery and of key screens in both themes,
  compared with tolerance; a difference requires an explicit update of the reference image in the
  same pull request.

## Performance tests

`benchmarks/` holds one scenario per `NFR-PERF` requirement, with its threshold. A run produces a
machine-readable report (percentiles per scenario, hardware description, versions).

| Run | Dataset | Hardware | Blocking |
|---|---|---|---|
| On pull requests touching the query path, grids or sheet engine | 1 million rows | Standard runner | Blocks on a regression over 20% against the main branch |
| Nightly | 10 million rows | Standard runner | Opens an issue on regression |
| Before release | 100 million rows, 20 simulated users | The reference server (`NFR-PERF`), operated by the project | Blocks the release |

The reference run cannot happen on hosted runners; until the project has the reference machine,
the release notes state the hardware actually used and which targets were verified.

## Accessibility and translation tests

| Check | How |
|---|---|
| Automatic rules (WCAG 2.2 AA subset) | axe on every component and at the end of every end-to-end story (`NFR-USE-002`) |
| Keyboard | Each end-to-end story has a keyboard-only variant for its main path (`FR-NAV-008`) |
| Contrast | Computed from the design tokens for every text and background pair, both themes; closes the measurement left open in the [design system](../03-ux/design-system.md) |
| Screen reader | Manual pass on the key screens each milestone, recorded in the milestone report |
| Translations | Build fails on a key missing in English or French, on an unused key, and on user-visible text outside translation files (`NFR-USE-004`) |
| Pseudo-locale | End-to-end smoke run with lengthened text to catch truncation |

## Manual testing

Kept to what cannot be automated: the usability sessions of `NFR-USE-001` before the first stable
release, the screen-reader pass, exploratory testing at each milestone following a short charter,
and the independent penetration test ([compliance.md](../04-security/compliance.md)).
