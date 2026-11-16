# ADR-0013 — Bundled Keycloak identity server; DataLab is an OpenID Connect client with server-side sessions

**Status:** Accepted (replaces the first draft, which implemented local accounts inside the API service)

## Context

DataLab must work offline with no external identity provider, and integrate with company single sign-on (`FR-WS-001`). Password storage, two-factor codes, lockout and password reset are security-critical features that mature open-source identity servers already provide.

## Decision

Keycloak (Apache-2.0) is shipped in the Compose file as the identity server, with a `datalab` realm created at install.

- **DataLab never sees a password.** The API service is only an OpenID Connect client (authorisation code flow with PKCE) of one issuer.
- **Local accounts** (`FR-WS-001`…`-004`, `-008`) are users of the bundled realm. Keycloak provides the password policy and common-password list, Argon2id hashing (`NFR-SEC-003`), time-based one-time codes, brute-force lockout and password reset by email. The sign-in pages use a DataLab theme built from the design tokens.
- **Company single sign-on** is configured as identity brokering in the realm (OpenID Connect in R1; Keycloak's SAML and LDAP federation are the basis for `FR-WS-009` in R2). Groups arrive in the token's groups claim (`FR-WS-006`).
- **External-only mode:** an organisation that already runs an OpenID Connect provider can point `DL_OIDC_ISSUER` at it; the `keycloak` service is then not started and local accounts are unavailable.
- **Sessions and tokens stay in DataLab.** Browser sessions are opaque identifiers in an HttpOnly, Secure, SameSite cookie, stored server-side, with a CSRF token for state-changing requests (`FR-WS-005`). API tokens are random, stored hashed, scoped and expiring (`FR-WS-007`). Deactivating a user deletes their DataLab sessions and tokens and disables the realm user (`FR-WS-021`); Keycloak back-channel logout ends DataLab sessions.
- **Administration:** DataLab's administration screens manage users, groups and authentication settings through the Keycloak administration API with a service account restricted to the `datalab` realm. The Keycloak console is reachable only by platform administrators.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Local accounts implemented in the API service | Lighter to run, but DataLab would own password hashing, two-factor, lockout and reset code; more security-critical code to write, review and keep correct |
| Another open-source identity server (Authentik, Zitadel, Ory, Authelia) | Keycloak is the most widely deployed, Apache-2.0 with no paid edition, and covers OIDC, SAML and LDAP |
| Stateless JWT sessions in the browser | Cannot be revoked immediately (`FR-WS-021`) |

## Consequences

One more service (a Java process, about 1 GB of memory) and one more database, both included in sizing, backup and upgrade. Keycloak versions are pinned and upgraded with DataLab releases. The mapping between a DataLab user and a realm user is the token subject; DataLab keeps its own user row for permissions, ownership and audit.
