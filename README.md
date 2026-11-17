# DataLab

DataLab is an open-source, self-hosted platform for data analysis and data science. It brings data
preparation, spreadsheets, a semantic data model, dashboards and notebooks together in one web
application, so that the same data moves between them without exports.

**Status:** specification complete and validated; implementation of milestone M1 (Foundation) has
started. No functional feature exists yet.

**License:** AGPL-3.0-or-later ([LICENSE](LICENSE)). Documentation: CC BY-SA 4.0.

## Quick start for contributors

On Linux, with `git`, `curl`, a C compiler, [`just`](https://just.systems),
[`uv`](https://docs.astral.sh/uv/) and [`rustup`](https://rustup.rs) installed:

```sh
just setup   # pinned Python, Rust, Node.js and pnpm, then all dependencies from the lock files
just check   # formatting, linters, type checkers, module boundaries and tests
```

`just --list` shows every command. [CONTRIBUTING.md](CONTRIBUTING.md) explains how to propose a
change.

## Specification map

| Folder | Content | Status |
|---|---|---|
| [docs/00-vision](docs/00-vision/) | Product vision, personas, competitive analysis, scope, glossary | Validated |
| [docs/01-requirements](docs/01-requirements/) | Functional and non-functional requirements, user stories, release plan | Validated |
| [docs/03-ux](docs/03-ux/) | Navigation, user flows, screen specifications, wireframes, design system | Validated |
| [docs/02-architecture](docs/02-architecture/) | Architecture decision records, C4 model, data model, deployment | Validated |
| [docs/04-security](docs/04-security/) | Threat model, authentication, authorization, secrets, audit, privacy, compliance | Validated |
| [docs/05-api](docs/05-api/) | API conventions and resource catalogue, query, chart and step formats, expression language, file format, Python library | Validated |
| [docs/06-quality](docs/06-quality/) | Test strategy, definition of done, CI/CD, conventions, review, licence and contribution rules | Validated |
| [docs/07-roadmap](docs/07-roadmap/) | Backlog, work package sheets for agents, traceability matrix | Validated |

Development agents start from [CLAUDE.md](CLAUDE.md).

## Conventions

- Documents are Markdown; diagrams are Mermaid, embedded in the documents.
- Every requirement has a stable identifier (`FR-<MODULE>-nnn`, `NFR-<AREA>-nnn`) that is reused in
  screens, architecture, tests and work packages.
- Each phase is reviewed and committed before the next one starts.
