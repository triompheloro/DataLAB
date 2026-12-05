# Continuous integration and delivery

The repository is hosted on GitHub and checked by GitHub Actions. Workflow files contain no logic
of their own: each job installs the pinned toolchains and calls a `just` command, so the same
checks run on a developer machine and the project can move to another forge by rewriting only the
workflow files.

## Development phase

While the project is in development (owner decision, 2026-12-05) the pipeline is reduced:

- No workflow runs on a pull request or after a merge. `pull-request.yml` and `main.yml` only run
  by hand (`workflow_dispatch`); their jobs and the required-check names are unchanged, so
  restoring the triggers brings the full pipeline back.
- Every check passes locally before a merge: `just check`, `just static-analysis`, and
  `just test-visual` when `packages/ui` changed. When they pass, the change is merged and pushed.
- The integration and security suites run once a day in the nightly, with the end-to-end suite
  and the coverage. The daily vulnerability scan is disabled.
- Before the first release this section is removed and the triggers are restored.

## Commands

| Command | Does |
|---|---|
| `just setup` | Installs pinned toolchains and dependencies from lock files |
| `just bindings` | Builds the bindings of the Rust core: the Python extension `datalab_core` into the environment and the WebAssembly module into `target/core-wasm/pkg` (#155); `lint` and `test` run it first |
| `just fmt` | Formats all code (`ruff format`, `prettier`, `rustfmt`) |
| `just lint` | Linters, type checkers, import boundaries, translation keys, Markdown links |
| `just test` | Unit, property, component and contract tests |
| `just test-integration` | Integration and security suites against containers |
| `just test-e2e [story]` | End-to-end tests, all or one user story |
| `just generate` | Regenerates the OpenAPI file, the TypeScript client and schema-derived files |
| `just licences` | Licence check of every dependency against the allow-list (`NFR-MNT-001`, ADR-0018) |
| `just audit-deps` | Known-vulnerability check of dependencies and images |
| `just coverage-requirements` | Requirement coverage report ([test-strategy.md](test-strategy.md)) |
| `just build` | Builds packages and container images |
| `just check` | `fmt` in check mode, `lint`, `test`, `generate` staleness, `licences` — what must pass before opening a pull request |

## Pipeline on a pull request

```mermaid
flowchart LR
    PR[Pull request] --> S1
    subgraph S1[Stage 1 · fast · under 10 min]
        F[Format and lint]
        T[Types]
        B[Module boundaries]
        G[Generated files current]
        L[Licences]
        SEC[Secret scan]
        U[Unit, property,<br/>component, contract tests]
    end
    S1 --> S2
    subgraph S2[Stage 2 · under 30 min]
        I[Integration tests]
        SS[Security suite]
        IMG[Build images]
        SA[Static analysis<br/>security rules]
        V[Dependency and image<br/>vulnerabilities]
    end
    S2 --> S3
    subgraph S3[Stage 3 · under 30 min]
        E[End-to-end, Chromium,<br/>stories touched]
        P[Performance smoke<br/>if query path touched]
        C[Coverage and<br/>requirement coverage]
    end
    S3 --> R[Review]
    R --> M[Merge queue:<br/>re-run on merged result]
    M --> MAIN[main]
```

Stages run in order so that a formatting mistake costs minutes, not an hour. Only jobs whose
inputs changed run (a documentation-only change runs lint, links and Mermaid syntax); a job that
is skipped for that reason reports success, never "skipped", so that required checks stay
meaningful.

## Required checks

A pull request cannot be merged unless all of these pass. The list is part of the branch
protection configuration, kept in the repository.

| Check | Fails when |
|---|---|
| Format, lint, types | Any finding; warnings are errors |
| Module boundaries | An import breaks the rules of [repository.md](../02-architecture/repository.md) |
| Generated files | OpenAPI file, TypeScript client or schema-derived files differ from a fresh generation |
| API compatibility | The OpenAPI file has a breaking change under `/api/v1` without the label and migration note of `NFR-MNT-005` |
| Licences | A dependency's licence is not on the allow-list, or is unknown |
| Secrets | A credential pattern appears in the change |
| Tests | Any failing test in stages 1–3; any new skipped test without an issue reference |
| Coverage | Below the thresholds of [test-strategy.md](test-strategy.md) |
| Requirement coverage | A requirement listed in the work package has no passing test citing it |
| Vulnerabilities | A high or critical vulnerability with an available fix in a dependency or image (`NFR-SEC-030`) |
| Static analysis | A finding of the security rule set that is not an accepted, recorded exception |
| Translations | Missing or unused key; visible text outside translation files |
| Accessibility | An automatic violation in a component or story touched |
| Specification | A broken link or unknown requirement identifier in `docs/`; a Mermaid block that does not parse |
| Pull request form | No work package reference, unticked checklist line without a reason, missing sign-off |
| Review | Approvals required by [review.md](review.md) missing |

## Main branch protection

- No direct pushes; changes arrive only through pull requests and the merge queue.
- Squash merge: one work package becomes one commit on `main`, with the pull request title as
  subject. For core areas the pull request's own history (tests first) stays visible in the pull
  request.
- Linear history; no force push; branches are deleted after merge.
- Administrators are subject to the same rules.
- Code-owner approval is required for the sensitive paths of [review.md](review.md).

## Scheduled runs

| When | What | On failure |
|---|---|---|
| Nightly | All end-to-end stories on three browser engines; full security suite including sandbox escape checks on a gVisor-capable runner; performance on 10 million rows; upgrade from the last release; backup and restore; long property-test and fuzz budgets; mutation testing of core areas | An issue is opened or updated, labelled by suite; the first failing commit range is recorded |
| Daily | Vulnerability scan of dependencies and of the published images; dynamic scan of a running stack | Issue with severity; high and critical block the next release |
| Weekly | Dependency update proposals, grouped by ecosystem, each as a normal pull request | — |

Hosted runners do not provide a GPU or the reference server. GPU sandbox tests (spike S4 and the
training path) and the 100-million-row run use a self-hosted runner operated by the project owner;
self-hosted runners never run pull requests from forks.

When the hosted runners cannot be used (for example the account's Actions minutes are blocked),
the repository variable `DL_RUNNER` names the label of a self-hosted runner operated by the
project owner, and every job that would run on `ubuntu-24.04` runs there instead. Pull requests
from forks still run on hosted runners. Deleting the variable brings every job back to the hosted
runners; the checks are the same either way.

## Pipeline security

| Rule | Why |
|---|---|
| Third-party actions are pinned by commit hash and listed in one reviewed file | A moved tag cannot change what runs |
| Workflows get read-only permissions by default; write permissions are granted per job | Limits what a compromised job can do |
| Pull requests from forks run without secrets and never on self-hosted runners | Untrusted code |
| Workflow files and `tools/` are a sensitive path with code-owner review | The pipeline is part of the supply chain (`T-SRC`) |
| Release signing uses short-lived identity tokens of the workflow, no long-lived signing key in secrets | Nothing to steal |
| Dependencies install from lock files with hashes; no network access during the build steps after dependency fetch | Reproducibility (`NFR-SEC-031`) |

## Release pipeline

A release is cut from `main` by tagging `vMAJOR.MINOR.PATCH`. The tag is created by the project
owner after the release checklist of [definition-of-done.md](definition-of-done.md).

```mermaid
flowchart LR
    TAG[Tag vX.Y.Z] --> ALL[Full suite:<br/>all tests, all browsers,<br/>security, upgrade, restore]
    ALL --> GATE{Release gate<br/>compliance.md}
    GATE -->|pass| BUILD[Build images<br/>x86-64 and ARM64]
    GATE -->|fail| STOP[Stop]
    BUILD --> REPRO[Rebuild and compare]
    REPRO --> SBOM[Bill of materials,<br/>third-party notices]
    SBOM --> SIGN[Sign images and archive]
    SIGN --> PUB[Publish: image registry,<br/>offline archive, Python library,<br/>release notes]
    PUB --> SMOKE[Install from published<br/>artefacts and smoke test]
```

Published artefacts:

| Artefact | Where | Notes |
|---|---|---|
| Container images | GitHub container registry | Signed; digest-pinned in the Compose file |
| Offline installation archive | Release page | Images, Compose file, operator tool, package mirror for the default environment (`NFR-OPS-002`) |
| `datalab` Python library | Python Package Index | Same version number as the platform |
| Bill of materials, third-party notices, checksums, signatures | Release page | `NFR-SEC-030`, `-031` |
| Source corresponding to the release | The tag | AGPL obligation |

Pre-releases (`-rc.N`) follow the same pipeline and are published as pre-releases. Nothing is
deployed automatically anywhere: DataLab is installed by its operators.
