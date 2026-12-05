# Secrets and cryptography

## What is encrypted, and what is not

| Data | At rest | In transit |
|---|---|---|
| Connection credentials, workspace secrets, mail and webhook credentials, single sign-on client secret | **Encrypted by DataLab** (envelope encryption, below) | TLS |
| Passwords of local accounts | Hashed with Argon2id by the identity server | TLS |
| Sessions, personal API tokens, setup and reset codes | Stored only as SHA-256 of a 256-bit random value | TLS |
| Keys: master key, token signing key, private certificate authority | Files on the `secrets` volume, readable only by the services that need them | Never transmitted |
| Extracts, uploads, models, checkpoints, notebook outputs, exports, result cache | **Not encrypted** (decision — `NFR-SEC-037`) | TLS |
| PostgreSQL data (metadata, documents, audit) | **Not encrypted**, except the secret values above | TLS |
| Backups | Secrets volume encrypted with the operator's passphrase; the rest as stored | Operator's choice |

Consequence stated to the operator at install and in the administrator guide: whoever obtains the
storage volume, the database files or an unencrypted backup can read the business data. An operator
who needs protection at rest places `DL_STORAGE_PATH` and `DL_PGDATA_PATH` on a volume encrypted by
the operating system (for example LUKS); DataLab needs no change and `datalab doctor` reports
whether the volumes are on an encrypted device.

## Algorithms

Only these primitives are used, through maintained open-source libraries. No home-made
cryptography.

| Purpose | Algorithm |
|---|---|
| Encryption of secrets | AES-256-GCM, random 96-bit nonce, associated data binding the value to its record |
| Key wrapping | AES-256-GCM under the master key |
| Password hashing | Argon2id (identity server) |
| Hash of high-entropy tokens, audit chain, file digests | SHA-256 |
| Signed tokens | Ed25519 |
| Audit checkpoints | HMAC-SHA-256 |
| Random values | The operating system's secure generator |
| Backup of the secrets volume | Passphrase → Argon2id → AES-256-GCM |
| TLS | 1.2 and 1.3; forward-secret suites only; TLS 1.3 between services |

## Key hierarchy

```mermaid
flowchart TD
    MK["Master key<br/>256 bits, file on the secrets volume<br/>generated at install"]
    WK["Workspace key<br/>one per workspace, random,<br/>stored wrapped in PostgreSQL"]
    PK["Platform key<br/>for platform-level secrets,<br/>stored wrapped in PostgreSQL"]
    S1["Connection credentials"]
    S2["Workspace secrets"]
    S3["Mail, webhook and<br/>single sign-on credentials"]
    SK["Token signing key<br/>file on the secrets volume"]
    AK["Audit checkpoint key<br/>file on the secrets volume"]
    CA["Private certificate authority<br/>files on the secrets volume"]

    MK -->|wraps| WK
    MK -->|wraps| PK
    WK -->|encrypts| S1
    WK -->|encrypts| S2
    PK -->|encrypts| S3
```

- A secret is stored as `{format version, algorithm, key id, key version, nonce, ciphertext}`.
  The associated data is that header, the secret's scope (workspace id, or the platform), its
  record id and the name of its column, so a ciphertext copied to another record, workspace or
  field does not decrypt. A wrapped data key has the same layout, with the master key's id, and
  is bound to its own id, version and scope.
- The master key is a file `keys/master/<id>.key` of the API's part of the secrets volume, the
  current one named in `keys/master/current`. The API service does not start when that file is
  missing, unreadable, not 256 bits, or readable by anyone but its owner (`T-STO-06`).
- Only the API service reads the master key. The query service receives a decrypted credential
  for the duration of one connection, over the internal TLS channel, and never stores it.
- Deleting a workspace deletes its key: its secrets become unrecoverable even from old database
  backups that still hold the ciphertexts.

## Rotation

| Key | Command | Effect | Service interruption |
|---|---|---|---|
| Master key | `datalab rotate-key master` | New key file; it becomes the current key, which services read each time they use the master key, so nothing restarts; every workspace and platform key is re-wrapped in one transaction, and the key is removed only once none is left under it. Each step is recorded on the secrets volume, so an interrupted rotation resumes where it stopped. The old key is kept until the operator confirms after a backup (`datalab rotate-key master --confirm`), then removed | None |
| Workspace key | Administration screen, per workspace | New key version; secrets re-encrypted in the background; old version deleted when done | None |
| Token signing key | `datalab rotate-key signing` | New key signs; the previous one is accepted for 15 minutes | None |
| Audit checkpoint key | `datalab rotate-key audit` | New checkpoints use the new key; a checkpoint signed by the old key records the change | None |
| Service certificates | Automatic, every 90 days; `datalab rotate-key certificates` on demand | New certificates from the private authority; services reload | None |
| Session cookies | Not a key: revoke all sessions from the administration screen | Everyone signs in again | Sign-in again |

Rotation is recommended yearly and required after any suspected exposure; the health page shows
the age of each key. Every rotation is audited.

## Handling rules for secrets

1. **Write-only in the interface.** A stored secret is never returned by the API; forms show
   "•••• saved" and offer only *Replace* (`FR-PREP-006` and screens in
   [screens-prepare-model.md](../03-ux/screens-prepare-model.md)).
2. **Never in logs, traces, error messages, audit entries, exports or document files.** A log
   filter redacts values of known secret fields; a test greps the logs of the integration suite for
   planted secret values.
3. **Never in sandboxes**, except workspace secrets requested by name by code the user runs, which
   are masked in outputs. Connection credentials never enter a sandbox (`FR-NB-045`).
4. **Never in the workspace export archive** (`FR-WS-083`): connections are exported without
   credentials and must be completed after import.
5. **In memory only as long as needed**; not cached in Valkey.
6. **Configuration:** `datalab.env` holds no secret. Secrets given by the operator (mail password,
   single sign-on client secret) are entered in the administration screen or as files on the
   secrets volume.

## Connection credentials

A connection's user and password (`FR-PREP-006`) are one secret: a JSON document sealed by the
workspace's key (`CONNECTION.credentials_enc`, field name `credentials_enc`, record identifier the
connection's), so that it does not decrypt in another record or workspace. The settings beside it
(host, port, database, TLS choice, custom authority certificate) hold no credential.

- Never in a response: reading or listing a connection gives `has_credentials` only; the dialog
  shows no stored value, and a change sends a new user or password or none.
- Never in a log, an audit entry, an error message or an export: a driver's message is returned
  to the person testing the connection with the user and the password removed, and the drivers'
  own loggers are silenced.
- Decrypted only for one call (a test, a browse, a preview): the API opens the secret in the
  request, hands it to the connector as a `SecretValue`, and keeps nothing.
- A connection is tested before its credentials are kept: a failed test saves nothing.

## TLS

| Link | Configuration |
|---|---|
| Browser → gateway | TLS 1.2+; certificate from the organisation's authority (`DL_TLS_MODE=provided`), from an internal ACME server (`auto`), or issued by the installation's private authority (`self-signed`, whose root the operator distributes to clients). HSTS; port 80 only redirects |
| Service → service, service → PostgreSQL and Valkey | TLS 1.3 with certificates from the private authority created at install; services present client certificates and accept only the expected peers (`NFR-SEC-001`): PostgreSQL accepts a role only from the certificate whose common name is that role; an HTTP service accepts only certificates of its callers' authority (the API: the gateway and its own health probe); Valkey, which cannot check names, accepts only clients holding its password, given only to the services that use it |
| Sandbox → data access listener | TLS with the private authority's root in the sandbox image; the sandbox token authenticates the caller |
| Query service → source databases | TLS always on; the server's certificate and name are verified by default, against the system's authorities or the connection's own authority (`ca_certificate`, PEM, replaces the system's); turning verification off needs an explicit option (`tls.verify: false`), shows a warning on the connection and is audited (`connection.tls_verification_disabled`). The name checked is the server's own, while the connection is made to the address the outgoing guard checked |
| Server → mail, webhooks, package repository | TLS required; certificate verification cannot be disabled |

## Verification

- Unit tests with known-answer vectors for the envelope format; tests that a ciphertext moved to
  another record fails to decrypt.
- Rotation of each key is exercised in the integration suite, with requests in flight.
- A scan of the repository and of built images for committed secrets runs in continuous
  integration.
- `datalab doctor` checks file permissions of the secrets volume, key ages, certificate expiry and
  the protocol versions actually offered by each listener.
