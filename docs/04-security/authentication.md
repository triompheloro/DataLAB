# Authentication

Decision: [ADR-0013](../02-architecture/adr/0013-authentication.md). Passwords and two-factor
secrets are handled only by the identity server (Keycloak). DataLab is an OpenID Connect client and
owns sessions and tokens.

## Identity server settings

The `datalab` realm is created by `datalab install` from a template in `images/keycloak/`. These
values are the defaults; those marked * can be changed in DataLab's administration screen, which
writes them through the Keycloak administration API.

| Setting | Value | Requirement |
|---|---|---|
| Password hashing | Argon2id | `NFR-SEC-003` |
| Password policy * | Minimum 12 characters, maximum 128, no composition rule, not the email, not in the shipped list of common passwords, not one of the last 3 | `FR-WS-002` |
| Two-factor * | Time-based one-time code (6 digits, 30 s), optional per user, can be made mandatory for all local accounts; 12 single-use recovery codes (the identity server's fixed number) | `FR-WS-003` |
| Brute-force protection * | After 5 failures, the account waits 30 s, then 30 s more after each further failure, up to 15 min (the identity server lengthens the wait linearly; it cannot double it); failures are forgotten after 12 hours; counters per account at the identity server, per address by the sign-in rate limit; the user and administrators are notified | `FR-WS-004` |
| Sign-in error | One message for unknown email, wrong password, and a locked or disabled account | `T-NET-07` |
| Password reset * | Single-use link, valid 30 minutes, sent by email when a mail server is configured (`DL_SMTP_URL`; its password is the secret `smtp_password`); otherwise a platform administrator sets a temporary password that must be changed at first sign-in | `FR-WS-008` |
| Self-registration | Off. Accounts are created by invitation or on first single sign-on | `FR-WS-020` |
| Email as user name | Yes; emails are unique and compared case-insensitively | — |
| Client | One confidential client for the API service; authorisation code flow with PKCE; exact redirect address; no implicit or password grant | — |
| Tokens from the identity server | Used once at sign-in to create the DataLab session, then discarded. Never sent to the browser | — |
| Administration console | The `datalab` realm's own console, reachable only from the allowed client ranges and only by platform administrators (realm role `platform-admin`, which holds that realm's administration roles); the `master` realm is never routed by the gateway; the service account used by DataLab is limited to the `datalab` realm | — |
| Sign-in pages | Served by the identity server under `/auth` with its own content security policy: every resource from the same origin, no framing; inline scripts of the identity server's pages are allowed there only | `T-NET-02`, `T-NET-08` |
| Company single sign-on * | Identity brokering (OpenID Connect); first sign-in creates the account; groups read from a configured claim | `FR-WS-006` |

**Settings check.** `tests/security/test_identity_server.py` reads the running realm of an
installed stack and compares each setting of this table with its value here, one test per
setting.

**First administrator.** On first visit, when no user exists, the installer's one-time setup code
(printed by `datalab install`) is required to create the first platform administrator. There is no
default account (`NFR-SEC-035`). The code is 160 random bits in base 32, printed in groups of four
by the install that generates the secrets, and kept only as its SHA-256 with its expiry (24 hours),
in the identity server's secrets folder (`setup_code`). A step of the realm's browser flow, DataLab's
own extension of the identity server (`images/keycloak/extension/`), replaces the sign-in form while
the realm has no user: it asks for the code, an email and a password under the password policy,
creates the user with the role `platform-admin`, signs them in, and marks the realm so that the step
never opens again, even if every user is later removed.

**Lockout safety.** Disabling a sign-in method is refused if it would leave no platform
administrator able to sign in. `datalab doctor --reset-admin` on the host creates a one-time
recovery link; this is audited.

## Sessions

| Property | Value |
|---|---|
| Identifier | 256 random bits, sent as cookie `__Host-dl_session`: `HttpOnly`, `Secure`, `SameSite=Lax`, `Path=/` |
| Storage | PostgreSQL, keyed by the SHA-256 of the identifier; the last activity is written at most once a minute. (A Valkey cache of 60 s may be added for performance; revocation must then delete the cached entry) |
| Content | User id, creation time, last activity, address and browser at creation, authentication method, two-factor used, the sealed identity token (see "Identity token at sign-out") |
| Idle timeout | 8 hours by default, `DL_SESSION_IDLE_MINUTES` (`FR-WS-005`) |
| Maximum lifetime | 7 days by default, `DL_SESSION_MAX_HOURS` |
| Renewal | The identifier is replaced at sign-in and when privileges change (new role, two-factor completed) |
| Revocation | Immediate: on sign-out, by the user from their session list, on deactivation (`FR-WS-021`), on password change, on back-channel logout from the identity server |
| Sign-out (#89) | `POST /auth/logout` revokes the session and answers 200 `{location}`. When the issuer publishes an `end_session_endpoint`, `location` is that address with `id_token_hint`, `client_id` and `post_logout_redirect_uri` `https://<DL_HOSTNAME>/signed-out`. The browser goes there, the identity server ends its own session, and the browser comes back to the signed-out page, which loads no data. Without an `end_session_endpoint`, `location` is `/signed-out`, and the answer sets the cookie `__Host-dl_signed_out` (Secure, HttpOnly, SameSite=Lax, 1 day). The next `/auth/start` from that browser then asks for `prompt=login` and clears the cookie |
| Identity token at sign-out | The callback keeps the identity token of each session, sealed with the secrets envelope in the session's row, only to name the session in `id_token_hint`. It is deleted when the session is revoked, never returned by the API and never logged |
| Re-authentication | `POST /auth/reauthenticate` returns the identity server's address with `prompt=login` and `max_age=0`; its callback gives the same session a new identifier and authentication time, refuses another person, and refuses a token whose `auth_time` is missing or earlier than the request (an issuer that ignored `prompt=login`). An endpoint that needs it answers 403 `reauthentication_required` when the last authentication is older than 10 minutes. Required before: creating an API token, changing two-factor, changing authentication settings, rotating keys, deleting a workspace, exporting the audit log |
| CSRF | A token bound to the session: derived from its identifier (SHA-256 with a fixed label), so it changes with the session and reveals nothing of it. The page reads it from the cookie `__Host-dl_csrf` (Secure, SameSite=Lax, readable by script) and sends it in the `X-DL-CSRF` header on every state-changing request; the `Origin` header must be `https://<DL_HOSTNAME>`. A refusal answers 403 |
| Sign-in request | Between `/auth/start` and `/auth/callback`: the state (only its SHA-256 is stored), the nonce, the PKCE verifier and the path to return to, in PostgreSQL for 10 minutes and used once; the state is also in the cookie `__Host-dl_sign_in` of the browser that started, and the callback refuses a state that is not this browser's |
| User | Found by the identity token's subject, never by email. The token's email and name update the user at each sign-in; an email held by another user refuses the sign-in. The platform flag follows the realm role `platform-admin` (claim `datalab_roles`); two-factor is read from the `amr` claim |

## Tokens

Every credential other than the session cookie is one of these. No other kind may be added without
updating this table and the threat model.

| Token | Issued to | Bound to | Lifetime | Form and storage | Accepted on |
|---|---|---|---|---|---|
| Personal API token | A user, on request (`FR-WS-007`) | User, scopes, optional workspace, optional address range | Chosen by the user, at most 1 year | `dlp_` + 256 random bits; shown once; stored as SHA-256; last use recorded | `/api` (header `Authorization: Bearer`) |
| Document token | A browser opening a document | User, document, access level (read or write) | 5 minutes, renewed while the document is open | Signed | `/sync` only |
| Kernel token | A browser attaching to a notebook kernel | User, notebook | 5 minutes, renewed | Signed | `/kernels` only |
| Sandbox token | A sandbox, through the launcher | User, workspace, object, sandbox id | 15 minutes, renewed by the launcher while the sandbox lives | Signed | Sandbox data access listener only |
| Service credential | Each DataLab service | Service name | Until rotated | Client certificate from the installation's private authority | Internal network only |
| Embed token (R2) | An embedding application | Dashboard, user attributes | Minutes | Signed | Embed route only |
| Setup code | The operator at install | First administrator creation | Until used, at most 24 hours | Random; stored hashed | Setup page only |

**Signed tokens** use one format: Ed25519 signature, fixed algorithm (the verifier never reads the
algorithm from the token), claims `iss`, `aud` (the single endpoint family that accepts it), `sub`,
`exp`, `jti` and the bindings above. The signing key is in the secrets volume and rotated with
`datalab rotate-key`; two keys are accepted during rotation. A token presented on an endpoint other
than its audience is refused and audited.

**Signed token details** (decided in issue #43):

| Rule | Behaviour |
|---|---|
| Form | JWT in compact form, algorithm `EdDSA` (Ed25519) only; header `kid` = first 16 hex characters of SHA-256 over a fixed label and the raw public key |
| Claims | All required: `iss` = `https://<DL_HOSTNAME>`, `aud` = one string among `sync`, `kernels`, `sandbox`, `embed`, `sub`, `iat`, `exp`, `jti` (random UUID). Bindings are extra claims and never replace a registered one |
| Lifetime | 1 second to 15 minutes; expiry checked against the service's clock, without leeway |
| Keys | `keys/token_signing.pem` signs; `keys/token_signing.previous.pem` is accepted while it exists (rotation removes it after 15 minutes). A key file readable by anyone but its owner is refused |
| Refusal | One error for the caller; the reason (`malformed`, `key`, `signature`, `audience`, `issuer`, `expired`) goes to the audit event of the endpoint that accepts the token kind |

**Personal API token scopes:** `read` (documents and data the user can view), `write` (documents),
`run` (jobs and code), `admin` (administration endpoints, only if the user is an administrator). A
token never exceeds the user's own rights and stops working when the user is deactivated.

**Personal API token rules** (decided in issue #37):

| Rule | Behaviour |
|---|---|
| Format | `dlp_` followed by 43 base64url characters without padding (256 random bits). Any other shape is malformed |
| Scope per endpoint | Each endpoint that accepts a token declares its scope; by default a safe method (`GET`, `HEAD`) needs `read` and any other method needs `write`. `run` and `admin` are declared by the endpoints that need them. `GET /me` needs `read`, `PATCH /me` needs `write` |
| Session only | `POST /auth/logout`, `POST /auth/reauthenticate`, `/me/sessions` and `/me/tokens` refuse any `Authorization` header with 403 `permission_denied`, before the session is read: a stolen token cannot create tokens or end sessions. `/auth/start` and `/auth/callback` take no credential and ignore the header |
| Token and cookie | On an endpoint that accepts a token, a request carrying both `Authorization: Bearer` and the session cookie is refused with 401; neither credential is used |
| One refusal | An unknown, malformed, revoked or expired token, a token of a deactivated user and a token used from outside its address range all get the same 401 `not_authenticated`. A refusal of a token that exists is audited as `auth.token_rejected` with a reason (`revoked`, `expired`, `deactivated`, `address`); unknown and malformed tokens are not audited |
| Comparison | The token is found by its SHA-256 through the unique index, then compared with the stored hash with a constant-time comparison |
| Last use | Written at most once a minute |
| Creation | `name` (1–100 characters), `scopes` (a non-empty subset of the four), `expires_at` (required, with a time zone, in the future, at most 365 days away), optional `workspace_id` (a workspace the user is a member of now, otherwise 404) and optional `allowed_range` (a CIDR network). `admin` needs a platform administrator, otherwise 403. The answer is 201 with the value, once; `auth.token_created` carries `token_id`, `scopes` and `expires_in_days` |
| Listing and revocation | `GET /me/tokens` lists the tokens not revoked, expired ones included, without the value or the hash. `DELETE` of one's own token not yet revoked answers 204 (`auth.token_revoked`); anything else is 404 |
| Workspace binding | Stored and carried by the request's caller; authorisation (WP-M1-11) restricts access to that workspace |

## Running as a user without the user

Scheduled jobs run with their owner's rights (`FR-WS-061`). The worker does not hold a user token:
it asks the API service for a security context for the job's owner at execution time. If the owner
is deactivated or has lost the needed permission, the job is suspended and administrators are
notified.

## Rate limits

| Endpoint | Limit (default) |
|---|---|
| Sign-in, password reset, setup | 10 per minute per address, in addition to account lockout |
| API with a personal token | 600 requests per minute per token |
| API with a session | 1,200 requests per minute per user |
| Sandbox data access | Per sandbox, sized by its resources |

Exceeding a limit returns status 429 with the time to wait. Limits are counted in Valkey; if Valkey
is unavailable, the sign-in limits fall back to PostgreSQL and the others are relaxed.

**Rate limit details** (decided in issue #43):

| Rule | Behaviour |
|---|---|
| Settings | `DL_RATE_LIMIT_SIGN_IN`, `DL_RATE_LIMIT_TOKEN`, `DL_RATE_LIMIT_SESSION` change the three defaults above |
| Window | Fixed windows of one minute, read from the service's clock; counter `<limit>:<key>:<minute>` kept 2 minutes in Valkey (`datalab:rate_limit:`) |
| Client address | The address the gateway resolved, which it alone passes to the API in `X-Forwarded-For` (behind `DL_TRUSTED_PROXIES`, the right-most untrusted address); the same address serves token address ranges and audit events |
| Sign-in | `/api/v1/auth/start` and `/api/v1/auth/callback`, per client address. The identity server's own pages: issue #25 |
| Session and token | Counted once the credential is accepted: per user for a session, per token for a personal token. A refused credential is not counted |
| Answer | Over the limit: 429 `rate_limited`, `Retry-After`, `RateLimit-Limit`, `RateLimit-Remaining`, `RateLimit-Reset` (seconds to the end of the window). A counted request within its limit carries the three `RateLimit-*` headers |
| Without Valkey | Valkey not answering within 0.5 s (the whole count, bounded): the sign-in limit counts in the PostgreSQL table `rate_limit_counter`, and the others are relaxed with the warning `ratelimit.store_unavailable` |
| Connection | `valkey:6379`, TLS 1.3 with the API's certificate, password `api/valkey_password` written by `datalab install`; the API does not start without it |

## Verification

- Automated tests for every row of the session and token tables: expiry, wrong audience, revoked
  user, replay after sign-out, tampered signature.
- Sign-in flows (password, two-factor, single sign-on, reset, lockout) are covered by end-to-end
  tests against the bundled identity server.
