# Milestone M1 report — Foundation

Written by WP-M1-24 on 2026-12-05, for the project owner, who accepts or refuses the milestone
([review.md](../06-quality/review.md)). It follows "Milestone" of
[definition-of-done.md](../06-quality/definition-of-done.md). The demonstration the owner plays by
hand is [m1-demonstration.md](m1-demonstration.md).

## Verdict proposed

**M1 is delivered and verified, except for three open points that only the owner can settle:**

1. The nightly suites have not been green for three nights in a row (criterion 6, open, see
   "Nightly suites").
2. The end-to-end stories fail on Firefox in two tests that crash the browser page while the
   accessibility checker runs on the editor frame (see "Known defects", D-1). Chromium and WebKit
   pass those tests; US-011 itself ran on Chromium only (see the checklist).
3. The sandbox escape suite passes on the development runtime (runc) and **fails 12 of 19 checks
   under gVisor**, the runtime ADR-0010 makes the default (known since spike S4: #237). Until that
   is fixed no user code should run on a real installation with the default runtime.

Everything else on the checklist is met, with the evidence below. Acceptance is the owner's act;
the record is at the end of this document.

## Checklist of the definition of done

| Item | State | Evidence |
|---|---|---|
| Every work package of the milestone is done | Met, with one exception by design | 42 of 44 are `done`; WP-M1-24 (this one) is in progress and WP-M1-25 (sheets of M2) follows it, as its sheet says |
| The requirement coverage report shows every requirement of the milestone with a passing test | Met | 73 requirements are assigned to M1 work packages; 71 had a passing test on the first run, and the two missing ones (`NFR-SEC-034`, `NFR-SEC-039`) are delivered by this work package's tests, which pass (section "Requirement coverage") |
| End-to-end tests of the stories the milestone completes pass on the three browser engines | **NOT MET for US-011** | US-011 (installation part) runs only in the `installation` project of `tests/e2e/playwright.config.ts` (Desktop Chrome), so it ran on Chromium only; the test was not extended. The technical stories run on the three engines: Chromium and WebKit pass, two tests fail on Firefox (D-1) |
| Nightly suites green for three consecutive nights | **Open** | See "Nightly suites" |
| No open defect of severity blocking or major | **Not met until the owner rules on D-1 and D-2** | D-1 (Firefox) and D-2 (gVisor) below; every other open defect is minor |
| The threat model was reviewed against what was built | Met | [threat-model.md](../04-security/threat-model.md), "Review against milestone M1"; checked by `tools/tests/test_threat_model.py` |
| A fresh installation succeeds with the documented single command, and the demonstration works on it | Installation met; demonstration waits for the owner | Installation in 27.7 s with the images present (section "Measured performance"); the end-to-end story plays its automatic part; the manual script is [m1-demonstration.md](m1-demonstration.md) |
| The project owner has accepted the milestone | Open | Record at the end |
| A milestone report is written | Met | This document |

## Acceptance criteria of WP-M1-24

| # | Criterion | State | Evidence and remarks |
|---|---|---|---|
| 1 | The US-011 installation test passes on a clean machine in continuous integration | Met, locally | Under the development-phase policy of [ci-cd.md](../06-quality/ci-cd.md) ("Development phase": no pipeline on pull requests; the checks pass locally, the nightly runs the suites) "in continuous integration" is replaced by the local run: `just test-e2e` installs a new stack under its own Compose project and removes it afterwards. `tests/e2e/US-011-installation.spec.ts` passed in that run, on a stack installed from nothing but the repository: first administrator by setup code, sign-in, workspace, a second user invited and signed in; with the pointer and by keyboard alone |
| 2 | The measured installation time on the minimum configuration is in the report and under 15 minutes | Met on a machine larger than the minimum; see the caveat | 27.7 s, images present. The machine has 24 threads and 15.3 GiB, not 4 cores: see "Measured performance" |
| 3 | `just coverage-requirements` shows no M1 requirement without a passing test | Met | See "Requirement coverage" |
| 4 | `asvs.yaml` holds one entry per level-1 and level-2 requirement of the pinned edition, copied from the official source; no `met` entry lacks a test; the lint passes | Met | 253 entries of ASVS 5.0.0 (70 of level 1, 183 of level 2), 32 `met`, 221 `gap`; see "ASVS mapping" |
| 5 | Every M1 threat control is linked to a test in the threat model | Met | 31 rows in the review table, covering 32 threats; six differences are recorded, one of them corrected in the text (see "Threat model review") |
| 6 | The nightly suites have been green for three consecutive nights | **Open, cannot be met today** | See "Nightly suites" |
| 7 | The milestone report exists with the required sections and lists every deviation with its specification question | Met | This document; "Deviations from the specification" |

## What was delivered

By area, with the work packages (the backlog holds each requirement):

- **Repository, toolchains, checks** (M1-01, -02): three languages, import-boundary and SQL lints,
  licence, vulnerability and specification checks, coverage and requirement-coverage tools.
- **Services and data** (M1-03, -04, -09, -10): the common service library, errors with a
  correlation reference, the metadata database with row-level security, the secrets envelope with
  resumable key rotation, the audit log with its hash chain, daily checkpoints and anchor.
- **Installation** (M1-05): one command, `./datalab install`, behind a gateway; TLS on every hop;
  no container as root; the setup code of the first administrator.
- **Sign-in and access** (M1-06, -07, -08, -11, -12, -13, -14): the bundled identity server,
  sessions and forgery protection, personal tokens with scopes and rate limits, the authorisation
  core with its matrix of tests, users, groups, workspaces and members, the catalogue with its
  recycle bin and search, the hardened API surface and the browser policy.
- **Application shell and screens** (M1-15 to -18, -26 to -33, -36): the design system, the shell,
  server events, sign-out that ends the identity server's session, workspace browser, home page
  and search, user settings, workspace settings, members and the share dialog, and the
  administration area (users, groups, workspaces).
- **Shared editing** (M1-19 to -22, -35, -37 to -42): the document core in Rust, bound to Python
  and WebAssembly, the sync service, the web document store, the editor frame with a test-only
  `scratch` kind, versions, publication, restore and the history panel.
- **Sandbox for user code** (M1-23, -43, -44): the launcher and base images, sandbox tokens and
  listener, the task kind end to end, and the escape suite of 13 checks.
- **This work package**: the installation story, the installation timing, the ASVS file and its
  lint, the threat model review, the demonstration script and this report.

What M1 does not give a user, by design: no document type a person can create from a screen
(sheets, notebooks, dashboards and models come later); the `scratch` kind that shows the editor
frame exists only in installations built with `DL_TEST_KINDS=scratch`.

## Requirement coverage

`just coverage-requirements` after `just test`, `just test-integration` and `just test-e2e` on this
machine: **73 requirements are assigned to M1 work packages and every one has a passing test.**
The first run (before this work package's tests) listed two without one: `NFR-SEC-034` (threat
model review: `tools/tests/test_threat_model.py`) and `NFR-SEC-039` (ASVS file:
`tools/tests/test_asvs.py`). Spike rows, which the tool also lists, are not counted (decision of
#142: spikes measure, they do not deliver).

Tests that ran for this milestone (this machine, 2026-12-05): Python unit and tools 697 (the first run counted 686, before
the tests of this work package), integration, security and operations 1,927 (all passed), TypeScript
431 (all passed), Rust 292 (all passed), end-to-end 3 US-011 tests (Chromium only) + 17 per engine
(Chromium and WebKit all passed; Firefox 2 failed, D-1).

## Nightly suites

Criterion 6 and the checklist item "green for three consecutive nights" are **open**. The facts at
the time of writing (`gh run list --workflow nightly.yml`):

| Start (UTC) | Result |
|---|---|
| 2026-12-05 10:42 | cancelled after 28 min |
| 2026-12-04 03:12 | failure after 21 h |
| 2026-12-03 00:29 | cancelled after 24 h |
| 2026-12-01 19:17 | cancelled after 24 h |
| 2026-11-30 11:35 | **success**, 45 min |
| 2026-11-29 10:24 | failure |
| 2026-11-28 10:27 | failure |
| 2026-11-27 10:51 | failure after 11 h |

One green night in the last eight. Three runs were cancelled after about 24 hours or less. The suites run on one self-hosted
runner, and the stack tests share ports 80 and 443, so they cannot overlap; the cause of each
failure was not investigated by this work package. The workflow is active but, per the owner's decision of
2026-12-05, no other pipeline runs; the suites were run locally for this report instead
(integration 1,927 tests in 20 minutes; end-to-end; escape suite), which shows the code passes
them but is not the criterion. The criterion is met when the nightly has been green three nights in
a row.

## Measured performance

| What | Target | Measured | Where |
|---|---|---|---|
| Installation from the repository, images present (`NFR-OPS-001`) | under 15 minutes | **27.7 s** (`datalab install` from start to healthy services, including the build step, which finds its layers in the cache) | `tests/operations/test_install_time.py`, recorded in `target/operations/install-time.json` |
| Machine | minimum: 4 cores, 16 GB, SSD ([nfr.md](../01-requirements/nfr.md)) | 12th Gen Intel i7-12850HX, **24 threads**, 15.3 GiB, NVMe SSD, Docker 28.5.2 | |
| Whole end-to-end stack, first installation including the web build | — | about 1.5 minutes (README of the suite) | `tests/e2e` |
| Sandbox start | `NFR-PERF-010` kernel ready in 5 s | 0.93 s under gVisor, 0.87 s under runc (spike S4, host of the spike) | spike S4 |

Caveat: the machine has six times the minimum's threads. The installation is dominated by waiting
for the identity server and the migrations, not by computation, and 27.7 s leaves a factor of 30
to the budget, but the measure was not repeated with the CPU limited to four cores, because the
container engine's cores cannot be limited from a test without administrator rights on the host.
Not measured: an installation that has to build every image from nothing (the budget says "images
already downloaded"). No performance target other than `NFR-OPS-001` belongs to M1.

## ASVS mapping

[asvs.yaml](../04-security/asvs.yaml) holds the 253 level-1 and level-2 requirements of
**ASVS 5.0.0**, the edition the project owner decided on 2026-12-05 (the 4.0.3 named earlier is
replaced and the chapter structure is that of 5.0: V1 to V17). Source: the official file
`OWASP_Application_Security_Verification_Standard_5.0.0_en.flat.json` of the repository
`OWASP/ASVS` at the tag `v5.0.0`, licence CC BY-SA 4.0; the checksum is recorded in the file's
header and `tools/asvs_generate.py` refuses another file. The text of each requirement is copied
by the script, never written by hand.

| Status | Entries |
|---|---|
| `met` (a control of M1, its specification document, requirement identifiers and tests that exist) | 32 |
| `gap` (default) | 221 |
| `not_applicable`, `operator` | 0 |

The lint, `tools/lint/asvs.py`, checks every rule of the file's header (one entry per official
requirement, known chapter and status, `met` with control, existing specification document,
existing requirement identifiers and existing tests, reasons, exceptions, and with `--source` the
official text and level of every entry) and has 17 negative fixtures. It runs in `just test`
(through `tools/tests/test_asvs.py`) and in `just lint` through the self-test of
`tools/lint/selftest.py`. It is **not yet a line of the `lint` recipe** because the `justfile` is
outside this work package's paths (specification question Q1 below).

Entries that M1 covers in part are `gap` with a `note` (V3.4.1: HSTS without `includeSubDomains`).
No `not_applicable` or `operator` decision was taken: the entries for WebRTC (V17), for
GraphQL (V4.3), for SAML and for the data-at-rest requirement (accepted risk R1) are candidates
for the owner or the reviewer, not decided here.

## Threat model review

Done as `NFR-SEC-034` asks, in [threat-model.md](../04-security/threat-model.md) ("Review against
milestone M1"): 31 rows covering 32 threats, each linking an M1 control to named tests, all of which exist and passed.
Differences found: **D1** the lockout notification of `FR-WS-004` is not built (#28); **D2** the
per-address limit does not cover the identity server's own pages (#25); **D3** HSTS has no
`includeSubDomains` (ASVS V3.4.1, Q2); **D4** the escape suite passes under runc and fails under
gVisor (D-2 below); **D5** the table said the network tests run in continuous integration, which
is the nightly during the development phase; **D6** continuous forwarding of the audit log
(`FR-WS-054`) is not built. D5 is corrected in the text of the review; the others are recorded
with their residual risk. The threats whose controls belong to later milestones are listed there.

## Spike verdicts

All five spikes are merged and their reports are in `docs/02-architecture/spikes/`. The
`spikes/` directory (code and raw results, disposable) is removed by this work package; its last version is
in the history at commit `99bdf78`, the last commit of `main` that holds it.

| Spike | Verdict | Consequence |
|---|---|---|
| S1 DuckDB at 100 million rows | Confirmed with changes, **provisional**: one user meets the targets at 100 million rows; twenty simultaneous users and a dashboard page at that size do not on the machine used, and nothing was measured on the reference server | Four changes to the query service design (memory per thread, narrow reads, one admission unit per dashboard page, mandatory result cache) before WP-M2-01; the reference-server run is still to do |
| S2 Sheet as a CRDT | Done: confirmed with changes (blocks of 1,024 rows loaded on demand) | Applies to collaboration.md before WP-M4-01 (#134, open) |
| S3 Expression language to SQL | Confirmed with changes: ADR-0008 unchanged, 19 clarifications to the specification | Questions #197 to #217 (G1 to G20), open, to settle before WP-M2-05 |
| S4 GPU training in the sandbox | **Partial**: the fallback (runc with the NVIDIA runtime) was measured at 1.1 % overhead; GPU training inside gVisor could not be measured here (driver 550.163.01 is not supported by `runsc nvproxy`) | Questions #235 to #245, open; risk R6 stays |
| S5 Code-to-form round trip | Confirmed with changes | Questions #221 to #224, open, before WP-M2-09 |

What `spikes/` held that later work packages may need (its text says): S1's data generator (to
move to `benchmarks/`, which no work package creates: Q4), S3's sample model and reference suite,
S5's corpus, S4's `checks.py`. They are recoverable from the repository history.

## Deviations from the specification

"Deviation" means a place where what was built or decided differs from the specification as it
stood at the start of M1. The coding agents asked a specification question each time, as
CLAUDE.md requires; **each question was answered under the owner's standing delegation and the
answer was written into the specification in the same pull request**, so for the first table the
specification and the code now agree. The second table lists the differences that remain.

### Decided and written into the specification

| Issue | What changed |
|---|---|
| #1, #6, #19, #137 | The licence allow-list gained `OFL-1.1`, `PSF-2.0`, `BlueOak-1.0.0`, `Unlicense`, `MIT-0`, `Unicode-3.0` and `Unicode-DFS-2016` |
| #2, #3, #4, #15 | Import rules: where `sandbox_api` and `db` sit; modules listed together may import each other through `service.py` and `schemas.py`; `docker` and `podman` are reserved to the launcher; only `services/common` imports the PostgreSQL driver |
| #8 | Rust branch coverage and the nightly compiler it needs |
| #9, #37, #57, #126, #136, #147, #158, #166, #172, #185, #24 | Work packages too large for one pull request were split (WP-M1-02, -08, -12, -18, -19, -20, -21, -22, -23, -33, -06), with new work packages in the backlog |
| #13 | The error reference names one request: the gateway creates the correlation identifier and never takes it from `traceparent` |
| #17 | Deployment: TLS variables, container user, gateway ports, peer-name checks at PostgreSQL and the API, the operator tool |
| #19, #21 | Key table and envelope binding; audit columns, checkpoints, anchor and the re-anchor command |
| #31, #43, #49, #63, #70, #85 | Sessions, configurable rate limits (`DL_RATE_LIMIT_*`), ownership gives `manage`, the audit event `object.details_changed`, API surface and shell decisions |
| #57, #119, #120, #149, #155, #178, #182 | The platform flag is not changed through the API; the workspace-creation entry; the end-to-end story needs the test-only `scratch` kind; the invited user's last name is optional; shape of the bindings; restore and history decisions |
| #77 | The design-system token source is `tokens.json`, not `tokens.ts` |
| #86, #89, #132 | Server events, sign-out ending the identity server's session, and user details for administration got their work packages (WP-M1-26, -28, -34) |
| #140, #142 | The sync service's order decides when two valid changes together exceed a schema bound; spikes measure and are not counted as delivering requirements |

### Differences that remain open

| Issue | Specified | Delivered |
|---|---|---|
| #28 | The user and administrators are informed of a lockout (`FR-WS-004`) | The account locks; nobody is notified |
| #25 | The identity server's sign-in pages are limited per address | Only the API's sign-in start is; the account lockout still applies |
| #32 | The first administrator in external-only mode | Nothing designates one |
| #113 | The profile picture of `SCR-SHELL-09` | The name only |
| #61 | Reassigning the objects of a personal workspace | Refused, because no one else is a member |
| #139 | `cargo-fuzz` needs NCSA, which is not on the allow-list | The fuzz target runs under proptest meanwhile |
| #134, #197 to #217, #221 to #224, #235 to #245 | The spike verdicts and their questions | Raised, not yet answered; they belong to M2, M4 and M6 |
| — (new, Q2) | HSTS applies to all subdomains (ASVS V3.4.1) | `max-age=31536000` without `includeSubDomains` |
| — (new) | "Continuous integration" runs every check | Replaced by the local checks and the nightly (owner's decision of 2026-12-05, ci-cd.md); this report uses the local run |
| — (D-2) | Sandboxes run under gVisor by default | Development mode (runc) with a warning; the escape suite fails under gVisor (#237) |

## Known defects

Severity as in the definition of done. Open `bug` issues: #117 and #125 (two flaky tests: minor).
73 `review-followup` issues are open: non-critical findings of reviews, scheduled with their work
packages; none was found blocking.

| Id | Defect | Severity proposed | State |
|---|---|---|---|
| D-1 (#255) | Firefox: `tests/e2e/foundation/document-history.spec.ts` (history lists, compares, restores) and `simultaneous-editing.spec.ts` (two browsers see each other's changes) crash the page at the accessibility check on the editor frame; reproduced twice at the same place; Chromium and WebKit pass; cause not determined (product or test harness) | Major if the cause is in the product, minor if it is in the harness: the owner decides | Filed (#255); 6 later tests of the same files did not run on Firefox because the files run in serial mode |
| D-2 | gVisor: 12 of the 19 escape-suite checks fail under `runsc` (check 2, 3, 4, 5, 9 twice, 11, 13, and four of the stack checks); the sandbox template does not work as is under gVisor (#237, found by spike S4) | Major: a requirement of M1 (`NFR-SEC-020`) is met only on the development runtime | #237 open; to schedule before any user code runs for real |
| D-3 | One failure of `three-users.spec.ts` in a full Chromium run (first sign-in of the invited editor, 30 s time-out); two later full runs and a repeated run passed | Minor | Not reproduced; watch in the nightly |
| D-4 | `tests/security` stack tests leave `datalab-sandbox-*` networks until the engine runs out of address pools (#226); this work package pruned 16 | Minor | Open |
| D-5 | The sandbox escape suite checks 7 and 8 have no data operation to call yet (the query service is M2); they pass on what exists | Minor | Complete with M2 (#185 decision) |

## Risks for the next milestone

1. **Sandbox runtime** (D-2): M2 parses uploads in a sandbox. Do not accept files on an
   installation that runs the development runtime; fix #237 first.
2. **Query service design** (S1): four changes to the design before WP-M2-01, and a
   reference-server run to clear the "provisional" verdict.
3. **Open specification questions**: 63 are open (expression language G1 to G20, steps, S4); the
   sheets of M2 (WP-M1-25) need the answers of G1 to G20 and #221 to #224 or they will be raised
   again by the agents that implement them.
4. **Continuous integration is reduced** (ci-cd.md): a defect is found by the nightly, a day late,
   and the nightly itself was green once in eight runs. The runner and the disk are the limit.
5. **ASVS**: 221 entries are gaps; M2 to M7 close them as they deliver the controls. The release
   gate of compliance.md blocks the release while a gap has no exception.
6. **Disk**: the container images and build cache reach 8 GB reclaimable on the development
   machine; the stack tests need the space.

## Limits of the end-to-end evidence

- The keyboard-only variant of US-011 is keyboard-driven for the first-run form, sign-in and
  dialogs, but it still uses `focus()`, `fill` and `click` in places (for example the invited
  user's first sign-in and some focus set-ups), so it is not strictly keyboard-only.
- The reused-stack branch of the first US-011 test (stack kept with `DL_E2E_KEEP=1`) returns
  early with an annotation: it is a soft skip, not a run of the first-administrator step.
- In `simultaneous-editing.spec.ts` the clipboard read-back assertion runs on Chromium only (the
  other engines do not grant the permission); the "copied" status check runs on all three.

## Specification questions raised by this work package

| # | Question | Proposed answer |
|---|---|---|
| Q1 (#248) | The `justfile` is outside the paths of WP-M1-24, so `lint-repository` does not run `tools/lint/asvs.py` | Add `uv run --locked python tools/lint/asvs.py` to `lint-repository`, and `--release --results target/test-results` to the release gate |
| Q2 (#249) | ASVS V3.4.1 level 2 asks that HSTS cover all subdomains; the gateway sends `max-age=31536000` | Add `includeSubDomains` in the gateway and in secrets-and-crypto.md; an operator who serves a sibling name over plain HTTP is told in the administrator guide |
| Q3 (#250) | A `gap` needs an exception with an owner and a date, but 221 entries cannot be given one now | The lint demands exceptions only with `--release`; the owner confirms |
| Q4 (#251) | S1's generator "moves to `benchmarks/`" and S3's model, S5's corpus and S4's `checks.py` are to be kept, but no work package or path receives them | Name the work packages that take them (M2-01, M2-05, M2-09, M1-44's successor) |
| Q5 (#252) | `compliance.md` says the ASVS summary follows the 4.0 chapters and that the mapping marks data at rest `met` by an operator control | Rewrite the summary table by the 17 chapters of 5.0 and use status `operator` for V14 data at rest |
| Q6 (#253) | The three-engine rule of the definition of done is met by running every story on Chromium, Firefox and WebKit; D-1 fails on Firefox | The owner decides whether a Firefox-only exclusion with an issue reference is accepted until D-1 is diagnosed |
| Q7 (#254) | No `not_applicable` or `operator` decision was taken in `asvs.yaml` (V17 WebRTC, V4.3 GraphQL, SAML are candidates) | The owner or reviewer decides |

## What the next work package should know

- WP-M1-25 writes the sheets of M2: it should take the open questions above (G1 to G20, #221 to
  #224, #134) as its inputs.
- `just test-e2e` now runs three engines and starts with the installation story, which creates the
  first administrator; a stack kept with `DL_E2E_KEEP=1` only checks that the setup page is gone.
- `tests/operations/test_install_time.py` times the session's installation by wrapping
  `Stack.tool` when the module is collected; the figure goes to `target/operations/`.
- `tools/asvs_generate.py` keeps the mapping of existing entries when run again; a new control
  sets its entry to `met` by editing the file, then `tools/lint/asvs.py` checks it.

## Acceptance record

| Date | Person | Decision | Defects found while playing [m1-demonstration.md](m1-demonstration.md) |
|---|---|---|---|
| 2026-12-05 | Project owner | Accepted, with the open items of this report (nightly criterion, Firefox #255, gVisor suite #237). Stated in the working session; the demonstration script was not recorded as played. | None recorded |
