# Rules for development agents

You are building DataLab from its specification. This file is read at the start of every session.
It tells you how to work; the specification under `docs/` tells you what to build.

## What to do in a session

1. Open [docs/07-roadmap/backlog.md](docs/07-roadmap/backlog.md). Take the **first** work package
   whose status is `ready`. Do one work package per session, never two.
2. Read its sheet in `docs/07-roadmap/work-packages/` and **every document its "Read first"
   section lists**, before writing anything.
3. Work on a branch `wp/<id>-<short-name>`. Set the status to `in progress` in your first commit.
4. In a core area (the sheet says so), write the failing tests first.
5. Run `just check` and `just static-analysis` (and `just test-visual` when `packages/ui`
   changed) until they pass. No CI runs on a pull request: the local run is the gate
   ([ci-cd.md](docs/06-quality/ci-cd.md), "Development phase").
6. Open a pull request with the checklist of
   [definition-of-done.md](docs/06-quality/definition-of-done.md). Set the status to `in review`.
7. When the review ([review.md](docs/06-quality/review.md)) has no fatal finding and the local
   checks pass, merge and push, then continue. The nightly runs the integration suites.

## The specification decides

- Order of authority: requirements (`docs/01-requirements`) → security (`docs/04-security`) →
  architecture and decision records (`docs/02-architecture`) → API contracts (`docs/05-api`) →
  screens (`docs/03-ux`) → the work package sheet. If two disagree, do not choose: ask.
- **Never guess and never decide silently.** If something is missing, contradictory or
  impossible, open a `spec-question` issue as [review.md](docs/06-quality/review.md) describes,
  set the work package to `blocked`, and stop. The specification is corrected first, then the
  code follows.
- Do not add features, options, endpoints, screens or dependencies the specification does not
  ask for. Do not leave disabled placeholders for future features.
- Stay inside the sheet's "Allowed paths". A change needed elsewhere is a specification question
  or another work package.
- If the work package is too large for one pull request of about 800 changed lines, propose a
  split as a specification question; do not deliver half of it.

## Rules that are never negotiable

1. **Wrong numbers are the worst defect.** A calculation must give the same result in a sheet, a
   dashboard, a notebook and the API. Never approximate silently; never hide an error value.
2. **Deny by default.** Every endpoint declares its permission and is checked on the server
   through `authz`. Hiding a button is not access control.
   Every new endpoint gets its rows in the authorisation matrix (`tests/security`).
3. **Every action that changes something writes an audit event**, in the same transaction, with
   no data value and no secret in it.
4. **User code runs only in a sandbox** started by the launcher. Never execute, evaluate or
   unpickle user-supplied content in a service process.
5. **Data is reached only through the query service with a security context.** No service opens
   an extract or a source connection on its own.
6. **Secrets** are never logged, returned by the API, written to a document or committed. Use the
   secrets envelope.
7. **No outside request.** The application loads nothing from another origin and sends no usage
   data. Server-side connections to user-supplied destinations go through the outgoing guard.
8. **Open-source components only**, with a licence on the allow-list of
   [contributing.md](docs/06-quality/contributing.md). A new dependency needs a justification in
   the pull request.
9. **Every document type lives on the shared-editing layer** (`dl-doc`, the sync service). No
   editor saves its document another way.
10. **All visible text is in the translation files**, English and French. Every screen works by
    keyboard and passes the accessibility checks, in both themes.
11. **Do not weaken a check to make it pass**: no skipped test, lowered threshold, disabled lint
    rule or loosened security setting without a specification question that allows it.

## Tests

- A requirement is delivered only when a passing test cites its identifier
  ([test-strategy.md](docs/06-quality/test-strategy.md), "Citing requirements").
- Each acceptance criterion of the sheet has at least one test. Test the refusals as carefully as
  the successes.
- Tests are deterministic: controlled clock, fixed seeds, no dependence on order or on the
  network.

## Code

- Follow [conventions.md](docs/06-quality/conventions.md) and the module boundaries of
  [repository.md](docs/02-architecture/repository.md). The import rules are enforced by lint.
- Generated files (`OpenAPI`, API client, bindings) are produced by `just generate`, never edited
  by hand.
- Commits follow Conventional Commits and carry `Signed-off-by` (DCO).
- Database changes are migrations; a migration already merged is never edited.

## Commands

| Command | Use |
|---|---|
| `just setup` | Install toolchains and dependencies |
| `just check` | Everything a pull request must pass locally |
| `just test`, `just test-integration`, `just test-e2e` | The test suites |
| `just generate` | Regenerate derived files |
| `just coverage-requirements` | Which requirement is cited by which test |

The full list is in [ci-cd.md](docs/06-quality/ci-cd.md).

## Where things are

| Need | Document |
|---|---|
| What a term means | [docs/00-vision/glossary.md](docs/00-vision/glossary.md) |
| What a requirement says | [docs/01-requirements](docs/01-requirements/README.md) |
| Which screen, component and work package a requirement belongs to | [docs/07-roadmap/traceability.md](docs/07-roadmap/traceability.md) |
| Where code goes | [docs/02-architecture/repository.md](docs/02-architecture/repository.md) |
| Why a technology was chosen | [docs/02-architecture/adr](docs/02-architecture/adr/) |
| An endpoint, its permission and its audit event | [docs/05-api/resources.md](docs/05-api/resources.md) |
| How a screen looks and behaves | [docs/03-ux](docs/03-ux/README.md) |
| A threat and its control | [docs/04-security/threat-model.md](docs/04-security/threat-model.md) |

## When you finish

In the pull request, state: what was delivered against each acceptance criterion, what was not
and why, every specification question raised, and anything the next work package should know.
Report failures as they are; a work package honestly reported as incomplete is better than one
reported as done that is not.
