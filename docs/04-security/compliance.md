# Compliance and verification

Three targets were chosen: GDPR ([privacy.md](privacy.md)), OWASP ASVS level 2 (`NFR-SEC-005`), and
evidence for organisations audited against ISO/IEC 27001 or SOC 2.

The mappings on this page are written from knowledge of these standards, not from a line-by-line
reading of their current editions. The quality phase turns the ASVS mapping into a checked file
(`NFR-SEC-039`); a statement of conformity is made only after that file is complete and an
independent review has been done.

## OWASP ASVS level 2

The detailed mapping lives in the repository as `docs/04-security/asvs.yaml` (created in the
quality phase): one entry per ASVS requirement with status (`met`, `not applicable` with reason,
`gap`), the DataLab control, and the test that proves it. A build check fails when an entry has no
test or when the file's ASVS version is older than the one pinned.

Summary by ASVS area:

| ASVS area | Where DataLab specifies it |
|---|---|
| Architecture, design and threat modelling | [threat-model.md](threat-model.md), [architecture](../02-architecture/README.md) |
| Authentication | [authentication.md](authentication.md) — identity server settings |
| Session management | [authentication.md](authentication.md) — sessions |
| Access control | [authorization.md](authorization.md) |
| Validation, sanitisation and encoding | [application-security.md](application-security.md) — API, browser |
| Stored cryptography | [secrets-and-crypto.md](secrets-and-crypto.md) |
| Error handling and logging | [audit.md](audit.md), [application-security.md](application-security.md) — errors |
| Data protection | [privacy.md](privacy.md), [secrets-and-crypto.md](secrets-and-crypto.md) |
| Communications | [secrets-and-crypto.md](secrets-and-crypto.md) — TLS |
| Malicious code | [application-security.md](application-security.md) — supply chain |
| Business logic | Quotas, rate limits, job limits ([authentication.md](authentication.md), [sandbox.md](../02-architecture/sandbox.md)) |
| Files and resources | [application-security.md](application-security.md) — files, outgoing connections |
| API and web services | [application-security.md](application-security.md) — API |
| Configuration | [application-security.md](application-security.md) — secure defaults, supply chain; [deployment.md](../02-architecture/deployment.md) |

**Known deviation to record in the mapping:** ASVS asks that sensitive data be protected at rest.
DataLab encrypts secrets but not business data files (decision, accepted risk R1). The mapping
marks this as met by an operator control (volume encryption) and the administrator guide says so.

## Evidence for ISO 27001 and SOC 2 audits

DataLab is not certified. An organisation running it is asked by its auditor to show that access
is controlled, activity is logged, changes are managed and data can be recovered. DataLab produces
that evidence (`NFR-SEC-040`).

| Audit question | Evidence from DataLab | Where |
|---|---|---|
| Who has access to what, and is it reviewed? | **Access review report**: every user with status, last sign-in, two-factor state, groups, workspace roles, capabilities, direct grants and outside shares; per workspace or global; CSV and PDF, dated and signed with the audit checkpoint key | Administration → Reports |
| Are joiners, movers and leavers handled? | Audit events `user.*`, `workspace.member_*`, `permission.*`; list of accounts inactive for N days; automatic suspension of schedules of deactivated users | Audit, Reports |
| Is privileged access controlled? | List of platform and workspace administrators; `workspace.admin_taken`, `admin.view_as_*`, `operator.admin_reset` events; re-authentication for sensitive actions | Audit, Reports |
| Is authentication strong? | Authentication settings report: password policy, two-factor requirement, lockout, session durations, single sign-on configuration | Administration → Authentication |
| Is activity logged and protected? | Audit log, chain verification results (`audit.verified`), forwarding status | [audit.md](audit.md) |
| Is data protected in transit and at rest? | TLS configuration report from `datalab doctor`; key ages; statement of what is and is not encrypted; whether volumes are on an encrypted device | Health page |
| Are changes controlled? | Document version history and publish events; installed version, upgrade history (`upgrade.completed`); signed release verification result | Health page, Audit |
| Can data be recovered? | Backup history (`backup.completed`) with size and duration; date and result of the last restore test | Health page |
| Are vulnerabilities managed? | Installed version against advisories; software bill of materials of the installed release | Health page |
| Is personal data known and governed? | Personal data report | [privacy.md](privacy.md) |
| Are third parties involved? | None at run time; list of allowed outgoing destinations | Administration → Network |

*Administration → Reports → Evidence pack* produces all of the above for a chosen period as one
archive, which is itself audited.

## Security verification

Security is verified at four levels. The quality phase fixes the tooling and the pipeline; this
table fixes what must exist.

| Level | What | When |
|---|---|---|
| Unit and property tests | Cryptographic envelope, token validation, decision function, security rewriter (every secured scan is filtered), sanitiser, formula neutralisation | Every change |
| `tests/security` suite | Authorisation matrix on every endpoint; row-level security on every access path; sandbox hardening checklist (13 checks); audit completeness and tamper detection; secret leakage scan of logs; request forgery cases (CSRF, origin, outgoing addresses); upload and archive bombs | Every change |
| Automated scanning | Static analysis with security rules, dependency and image vulnerabilities, secret scanning, licence check, dynamic scan of the running application against the ASVS checks that can be automated | Every change and daily |
| Review | Threat model review for changes at a trust boundary (`NFR-SEC-034`); second reviewer for the modules `auth`, `authz`, `audit`, `security`, `guard`, the launcher and the sandbox templates; independent penetration test before the first stable release and after major changes | Per change / per release |

**Fuzzing.** Continuous fuzzing targets the parsers that face users: the expression language, the
user SQL guard (searching for a statement that passes the guard and touches a forbidden function
or table), document update validation in the sync service, and the file format importers.

**Release gate.** A release is not published if: any test of the security suite fails; a high or
critical vulnerability with an available fix is open; the ASVS mapping has a `gap` entry without
an accepted, dated exception; the threat model has an unreviewed change.

## Traceability

| Requirement | Specified in |
|---|---|
| `NFR-SEC-001` | [secrets-and-crypto.md](secrets-and-crypto.md) — TLS |
| `NFR-SEC-002` | [secrets-and-crypto.md](secrets-and-crypto.md) — key hierarchy, rotation |
| `NFR-SEC-003` | [authentication.md](authentication.md) |
| `NFR-SEC-004` | [authorization.md](authorization.md) |
| `NFR-SEC-005`, `-039` | This page |
| `NFR-SEC-006`, `-008`, `-009`, `-010`, `-022` | [application-security.md](application-security.md) |
| `NFR-SEC-007` | [application-security.md](application-security.md) — queries; [query-engine.md](../02-architecture/query-engine.md) |
| `NFR-SEC-020`, `-021` | [sandbox.md](../02-architecture/sandbox.md); hardening checklist |
| `NFR-SEC-030`…`-033`, `-035`, `-036` | [application-security.md](application-security.md) |
| `NFR-SEC-034` | [threat-model.md](threat-model.md) |
| `NFR-SEC-037` | [secrets-and-crypto.md](secrets-and-crypto.md) |
| `NFR-SEC-038` | [privacy.md](privacy.md) |
| `NFR-SEC-040` | This page — evidence |
| `NFR-SEC-041` | [authorization.md](authorization.md) — platform administrators |
| `FR-WS-001`…`-008` | [authentication.md](authentication.md) |
| `FR-WS-030`…`-046` | [authorization.md](authorization.md) |
| `FR-WS-050`…`-055` | [audit.md](audit.md) |
| `FR-WS-084` | [privacy.md](privacy.md) |
