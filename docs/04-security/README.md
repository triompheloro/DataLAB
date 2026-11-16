# Security

How DataLab protects data, accounts and the server it runs on. This folder turns the security
requirements (`NFR-SEC`, `FR-WS`) and the [architecture](../02-architecture/README.md) into
controls precise enough to implement and test.

## Documents

| Document | Content |
|---|---|
| [threat-model.md](threat-model.md) | Assets, actors, trust boundaries, threats (STRIDE) with their controls, accepted risks |
| [authentication.md](authentication.md) | Identity server settings, sessions, every kind of token |
| [authorization.md](authorization.md) | Roles, permissions, capabilities, decision algorithm, row-level security |
| [secrets-and-crypto.md](secrets-and-crypto.md) | Key hierarchy, encryption of secrets, TLS, rotation, what is not encrypted |
| [audit.md](audit.md) | Audit event catalogue, tamper evidence, retention, forwarding |
| [application-security.md](application-security.md) | Browser, API, uploads, user SQL, outgoing requests, sandbox hardening, supply chain |
| [privacy.md](privacy.md) | Personal data and GDPR functions |
| [compliance.md](compliance.md) | OWASP ASVS level 2 mapping, evidence for ISO 27001 and SOC 2 audits, security verification |

## Scoping decisions

| Topic | Decision | Consequence |
|---|---|---|
| Network exposure | **Internal network only.** DataLab is reached from the organisation's network or VPN, never published on the internet | The gateway accepts clients only from configured address ranges (`NFR-SEC-036`). The threat model centres on signed-in users, compromised accounts and untrusted code and files. Web controls stay at ASVS level 2 regardless: an internal network is not a trusted network |
| Encryption of data files | **Not encrypted by DataLab.** Secrets (credentials, keys, tokens) are encrypted; extracts, uploads, models and outputs are stored in clear on the storage volume | A stolen or copied disk exposes the data. This is an accepted risk ([threat-model.md](threat-model.md#accepted-risks)); operators who need protection at rest encrypt the volume with the operating system, which DataLab supports without change (`NFR-SEC-037`) |
| Compliance targets | **GDPR**, **OWASP ASVS level 2**, and **evidence for ISO 27001 / SOC 2 audits** | Privacy functions in [privacy.md](privacy.md); control mapping and evidence reports in [compliance.md](compliance.md). DataLab is not itself certified: it gives the organisation what its auditor asks for |

## Principles

1. **Deny by default.** Nothing is readable, runnable or reachable unless a rule grants it
   (`FR-WS-030`).
2. **Checks on the server, on every path.** The interface hides what the server refuses; it never
   decides. Data access is enforced in one place, the query service
   ([ADR-0014](../02-architecture/adr/0014-authorisation-in-the-query-path.md)).
3. **User code and user files are hostile.** They run and are parsed only in sandboxes
   ([ADR-0010](../02-architecture/adr/0010-sandbox-for-user-code.md)).
4. **Least privilege between services.** Each service holds only the credentials and network
   routes it needs; two privileges are monopolies (reading data files, creating containers).
5. **Short-lived, narrow tokens.** Every token names one user and one purpose and expires in
   minutes, except personal API tokens, which the user scopes and dates.
6. **Secure without configuration.** No default password, no debug endpoint, secrets generated at
   install (`NFR-SEC-035`).
7. **Everything security-relevant is audited**, and the audit log is tamper-evident
   (`FR-WS-050`…`-052`).
8. **No security by obscurity.** The product is open source; every control must hold with the
   attacker reading the code.

## New requirements added in this phase

Appended to [nfr.md](../01-requirements/nfr.md) and
[fr-07-workspace-admin.md](../01-requirements/fr-07-workspace-admin.md); existing identifiers are
unchanged. All are R1 and belong to milestone M7 (Governance), except `NFR-SEC-036` and `-037`
(M1).

| ID | Summary |
|---|---|
| `FR-WS-038` | Restricted folders and objects |
| `FR-WS-085` | Personal-data tag on columns |
| `FR-WS-086` | Personal data report |
| `FR-WS-087` | Retention rule on a dataset |
| `FR-WS-088` | Immediate purge of previous versions and caches |
| `FR-WS-089` | Editable privacy notice |
| `NFR-SEC-036` | Client address ranges allowed by the gateway |
| `NFR-SEC-037` | Data files not encrypted by DataLab; volume encryption documented and supported |
| `NFR-SEC-038` | Personal data inventory, minimisation and pseudonymisation on account deletion |
| `NFR-SEC-039` | ASVS level 2 control mapping kept with the code, each control linked to a test |
| `NFR-SEC-040` | Access review and evidence reports for audits |
| `NFR-SEC-041` | Platform administrators have no implicit access to workspace data |

## Identifiers

- Threats: `T-<AREA>-nn` in [threat-model.md](threat-model.md).
- Audit events: `<object>.<action>` in [audit.md](audit.md).
- Security tests cite the threat or requirement they verify (`NFR-MNT-002`).
