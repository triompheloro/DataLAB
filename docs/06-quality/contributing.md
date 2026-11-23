# Licence, contribution and release policy

## Licence

| Item | Rule |
|---|---|
| DataLab source | **AGPL-3.0-or-later** (`NFR-MNT-001`). `LICENSE` at the root; an SPDX line in every source file |
| `datalab` Python library, generated TypeScript client | AGPL-3.0-or-later as well in R1. Scripts that merely call the HTTP API are not derivative works; whether to relicense the client library under a permissive licence to ease use inside closed code is an open question for the project owner |
| Documentation and specification | Creative Commons Attribution-ShareAlike 4.0 |
| User content | Documents, data and models created with DataLab belong to their authors; the licence of DataLab does not extend to them |
| Dependencies | Only licences on the allow-list ([ADR-0018](../02-architecture/adr/0018-open-source-components-only.md)), checked on every change |
| Name and logo | Not covered by the code licence; a short trademark note says forks must use another name |

Dependency licence allow-list (kept as a file in `tools/`, changed only by a reviewed pull
request): MIT, BSD-2-Clause, BSD-3-Clause, ISC, Apache-2.0, MPL-2.0, LGPL-2.1-or-later,
LGPL-3.0-or-later, GPL-3.0-or-later, AGPL-3.0-or-later, PostgreSQL, Python-2.0, PSF-2.0, Unicode
(SPDX `Unicode-3.0` and `Unicode-DFS-2016`), Zlib, CC0-1.0, 0BSD, MIT-0, BlueOak-1.0.0, Unlicense, and OFL-1.1 for fonts ([ADR-0018](../02-architecture/adr/0018-open-source-components-only.md)). Refused: SSPL, Business Source License, Elastic License, Commons Clause,
"source-available" terms, GPL-2.0-only (incompatible with AGPL-3.0), and anything unknown. A
dependency whose licence the tool cannot determine is treated as refused until a human records it.

`THIRD-PARTY-NOTICES` is generated at release from the bill of materials.

## Contributions

- **Developer Certificate of Origin**, no contributor licence agreement: each commit carries
  `Signed-off-by`, by which the contributor certifies the right to submit the work under the
  project licence. Copyright stays with contributors. Consequence, stated openly: the project
  cannot later be relicensed without the agreement of its contributors.
- **Work written with AI assistance** is accepted under the same certificate: the person who
  submits it is responsible for it, has read it, and marks the assistance with a `Co-Authored-By`
  line. Code copied from a source with an incompatible licence is refused whatever produced it.
- **Before coding**: a change of behaviour starts with an issue; anything touching requirements
  starts with a change to the specification. Small fixes can go straight to a pull request.
- **Rules**: everything in this folder applies to every contributor equally.

## Project files at the repository root

| File | Content |
|---|---|
| `README.md` | What DataLab is, status, quick start, links |
| `LICENSE`, `THIRD-PARTY-NOTICES` | Licence texts |
| `CONTRIBUTING.md` | Short practical version of this page: set-up, `just check`, pull request steps |
| `CODE_OF_CONDUCT.md` | Contributor Covenant 2.1 |
| `SECURITY.md` | How to report a vulnerability, supported versions |
| `GOVERNANCE.md` | Who decides: the project owner as maintainer in R1; how maintainers are added |
| `CHANGELOG.md` | "Keep a Changelog" format, one section per release, "Unreleased" on top |
| `CLAUDE.md` | Rules for development agents (written in the backlog phase) |
| `CODEOWNERS`, issue and pull request templates | Under `.github/` |

## Vulnerability reports

| Step | Rule |
|---|---|
| Channel | Private vulnerability reporting of the repository, or the address in `SECURITY.md`. Never a public issue |
| Acknowledgement | Within 3 working days |
| Assessment | Severity by CVSS, within 10 working days |
| Fix | Developed in a private fork; target 30 days for high and critical, 90 days otherwise |
| Release | A patch release for every supported version, with an advisory and credit to the reporter if they wish |
| Disclosure | Coordinated, after the fix is available |

These are targets of a volunteer project, not a contractual commitment; `SECURITY.md` says so.

## Versions

| Topic | Rule |
|---|---|
| Scheme | Semantic versioning `MAJOR.MINOR.PATCH`, one number for the platform, the images and the `datalab` library |
| Before 1.0 | Milestones M1…M7 are released as `0.1`…`0.7`; anything may change between them, with upgrade notes. M8 (hardening and release) produces release candidates and then `1.0.0`, which is R1 complete |
| From 1.0 | The public contracts of the [API](../05-api/README.md) — `/api/v1`, the `datalab` library, the file format, the expression language — do not break within a major version (`NFR-MNT-005`, `-006`) |
| Deprecation | Announced in release notes and by a response header or warning; kept for at least two minor releases |
| Upgrade path | From any patch of the previous minor to the next minor, directly; skipping a minor is not supported and the operator tool refuses it with a clear message |
| File format | Older document versions are always readable and migrated automatically; a newer file is refused by an older DataLab with a clear message |
| Support | Fixes for the latest minor release; security fixes also for the minor before it (`NFR-SEC-033`) |
| Cadence | No fixed calendar in R1: a release when a milestone is accepted; patch releases as needed |
