# Review

Three levels of review, by increasing cost: machines on everything, a reviewer agent on every work
package, the project owner on sensitive areas and at each milestone.

```mermaid
flowchart TD
    A[Author agent<br/>implements the work package] --> C{Required checks}
    C -->|fail| A
    C -->|pass| R[Reviewer agent<br/>fresh context]
    R -->|changes requested| A
    R -->|approved| S{Touches a<br/>sensitive path?}
    S -->|no| Q[Merge queue]
    S -->|yes| H[Project owner review]
    H -->|changes requested| A
    H -->|approved| Q
    Q --> M[main]
    A -. specification question .-> O[Project owner answers;<br/>specification updated]
    O -.-> A
```

## Roles

| Role | Who | Does |
|---|---|---|
| Author | A development agent (or a human contributor) | Implements one work package, opens the pull request, answers review |
| Reviewer | A second agent started with a fresh context: the repository, the work package and the pull request, never the author's conversation | Reviews every pull request against the checklist below |
| Project owner | The human maintainer | Reviews sensitive paths, answers specification questions, accepts milestones, tags releases |
| Outside contributor | Anyone | Same rules; their pull requests are always reviewed by the project owner as well |

The reviewer is independent by construction: it does not share the author's context, does not
modify the author's branch, and can only approve or request changes with reasons. An author never
approves its own work.

## What the reviewer agent checks

Machines already checked format, types, tests and thresholds. The reviewer looks at what they
cannot judge:

1. **Scope.** The change does what the work package says, all of it, and nothing else.
2. **Specification.** Behaviour matches the cited requirements, screens and contracts — the
   reviewer reads them, not only the pull request description.
3. **Tests mean something.** Each acceptance criterion has a test that would fail if the behaviour
   were wrong; no test asserts only that code runs; no test was weakened to pass. For core areas,
   the history shows tests before implementation.
4. **Failure paths.** Missing permission, invalid input, dependency down, concurrent edit.
5. **Security.** Permission check and audit event on every new action; inputs bounded; nothing
   sensitive logged; no new way around the `SecurityContext`.
6. **Design.** Module boundaries respected in spirit, not only by the import linter; no
   duplication of something that exists; no speculative generality.
7. **Honesty of the pull request.** What it claims was verified was verified; anything not done is
   stated.

The review ends with one of: *approve*; *request changes* with a numbered list, each item citing
the rule or requirement it rests on; *escalate* to the project owner when the reviewer and author
disagree after two rounds, or when the specification itself looks wrong.

## Sensitive paths

Changes to these paths need the project owner's approval in addition to the reviewer agent. The
list is the `CODEOWNERS` file of the repository; the forge enforces it.

| Path | Reason |
|---|---|
| `services/api/datalab_api/auth/`, `authz/`, `audit/` | Authentication, authorisation, audit |
| `services/common/` (security context, cryptography, configuration) | Everything depends on it |
| `services/query/datalab_query/security/`, `guard/` | Row-level security, user SQL guard |
| `services/launcher/`, `images/` | Sandbox isolation, identity server image |
| `services/api/datalab_api/sandbox_api/` | The listener sandboxes can reach |
| `crates/dl-sync/` (authorisation and validation of updates) | Document integrity |
| `deploy/` | Secure defaults, network exposure, backup |
| `.github/`, `tools/`, lock files of the build toolchain | Supply chain |
| Database migrations | Data loss |
| `docs/04-security/`, `docs/02-architecture/adr/`, `docs/06-quality/` | The rules themselves |
| Licence allow-list, lint and coverage configuration, required-check list | "No silent weakening" |

A change at a trust boundary also updates the threat model in the same pull request
(`NFR-SEC-034`).

## Specification questions

Agents implement the specification; they do not decide product behaviour. When an author or
reviewer finds the specification wrong, contradictory or silent on something that changes
behaviour:

1. Stop that part of the work; do not guess.
2. Open an issue labelled `spec-question`: the documents and identifiers concerned, the question,
   the options seen, the option recommended and why.
3. The project owner answers. The answer is written into the specification (and a decision record
   if it changes the architecture) before or with the code that depends on it.
4. Work on parts not affected continues meanwhile.

A choice with no visible effect on behaviour, contracts or security (a private name, an internal
structure) is the author's to make and needs no question.

## Milestone acceptance

At the end of each milestone the project owner receives the milestone report
([definition-of-done.md](definition-of-done.md)) and a running installation, plays the
demonstration script, and either accepts or lists defects with severity. Work on the next
milestone's sensitive packages does not start before acceptance; other work may continue.

## Response to defects found after merge

| Found | Action |
|---|---|
| `main` broken | Revert first, investigate after |
| Blocking defect | A fix work package ahead of everything else, with a regression test that fails before the fix |
| Security vulnerability | Handled privately as [contributing.md](contributing.md) describes; fixed, released, then disclosed |
| Recurring kind of defect | A machine check or a line in this page is added so the next one is caught earlier |
