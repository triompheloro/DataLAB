# Quality

How DataLab is built so that it stays correct, secure and maintainable while most of the code is
written by development agents. This folder is the rule book that every work package of the
[backlog](../07-roadmap/) is held to.

## Documents

| Document | Content |
|---|---|
| [test-strategy.md](test-strategy.md) | Kinds of tests, where each lives, what must be tested first, test data, performance and accessibility testing |
| [definition-of-done.md](definition-of-done.md) | The checklist a work package must pass, and the milestone and release checklists |
| [ci-cd.md](ci-cd.md) | Continuous integration pipeline, required checks, release pipeline |
| [conventions.md](conventions.md) | Code, naming, error, logging, translation and accessibility conventions per language; Git and commit rules |
| [review.md](review.md) | Who reviews what: reviewer agent, human review of sensitive areas, milestone acceptance |
| [contributing.md](contributing.md) | Licence, contribution rules, project files, versioning and support policy |
| [../04-security/asvs.yaml](../04-security/asvs.yaml) | OWASP ASVS mapping file: structure and chapter mapping; requirement entries are filled from milestone M1 |

## Scoping decisions

| Topic | Decision | Consequence |
|---|---|---|
| Hosting | **GitHub**, with GitHub Actions for continuous integration | [ci-cd.md](ci-cd.md). Every check is a `just` command that runs identically on a developer machine; the workflow files only call them, so the project is not tied to the forge. GitHub is a service used to build DataLab, not a component of it, so [ADR-0018](../02-architecture/adr/0018-open-source-components-only.md) is not affected |
| Review | **A reviewer agent on every work package; the project owner on sensitive areas and at each milestone** | [review.md](review.md). Sensitive areas are listed by path and enforced by the forge |
| Testing | **Tests first for the core; tests with the code elsewhere** | [test-strategy.md](test-strategy.md). The core is where a defect gives wrong numbers or leaks data: expression language, sheet engine, query path, authorisation, sandbox, audit, cryptography |

## Principles

1. **A requirement is done when a test that cites it passes.** Identifiers (`FR-…`, `NFR-…`,
   `T-…`, `US-…`) appear in test names or markers; a report lists requirements without a test
   (`NFR-MNT-002`).
2. **Everything checkable is checked by a machine.** Format, lint, types, licences, contracts,
   translations, accessibility rules, module boundaries. Review is for what machines cannot judge.
3. **One command, same result everywhere.** `just check` on a laptop runs what continuous
   integration runs.
4. **The main branch always works.** Nothing is merged with a failing or skipped required check;
   a broken main branch is fixed or reverted before anything else.
5. **Small changes.** One work package, one pull request, reviewable in one sitting.
6. **No silent weakening.** Disabling a test, lowering a threshold, adding a lint exception or a
   licence exception is itself a reviewed change with a written reason.
7. **Agents and humans follow the same rules.** There is no faster path for either.
