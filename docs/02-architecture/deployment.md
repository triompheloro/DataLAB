# Deployment

R1 is deployed with Docker Compose on one Linux server (`NFR-OPS-001`). Decision:
[ADR-0017](adr/0017-docker-compose-first.md).

## Topology

```mermaid
flowchart TB
    user([Browser]) -->|443| gw

    subgraph host [Linux server]
        subgraph edge [network: edge]
            gw[gateway<br/>Caddy]
        end
        subgraph internal [network: internal]
            api[api ×N]
            sync[sync]
            query[query]
            worker[worker]
            launcher[launcher]
            kc[keycloak]
            pg[(postgres)]
            vk[(valkey)]
        end
        subgraph sbx [network: sandbox — no route to internal]
            egress[egress-proxy<br/>allow-list]
            k1[kernel sandboxes]
            t1[training and task sandboxes]
        end
        vol1[/volume: pgdata/]
        vol2[/volume: storage/]
        vol3[/volume: secrets/]
        rt{{container runtime<br/>+ gVisor}}
        gpu{{NVIDIA GPU<br/>optional}}
    end

    gw --> api
    gw --> sync
    gw --> kc
    kc --> pg
    api --> pg & vk & query & launcher & kc
    sync --> pg
    worker --> pg & query & launcher
    query --> vk & pg
    query --- vol2
    api --- vol2
    pg --- vol1
    api --- vol3
    launcher --> rt
    rt --> k1 & t1
    t1 --- gpu
    k1 & t1 -->|data access API only| api
    k1 & t1 -.->|if allowed| egress
```

| Service | Image | Networks | Volumes | Notes |
|---|---|---|---|---|
| `gateway` | Caddy + built web app | edge, internal | certificates | Only service with a published port (443, and 80 for redirect) |
| `api` | Python | internal, and each task sandbox's own network while the sandbox lives (sandbox listener only) | storage, audit (the anchor), secrets (read-only) | Stateless; two listeners: main API (8000, TLS, with a client certificate) and the sandbox listener (`DL_SANDBOX_PORT`, default 8090, plain HTTP: a sandbox holds no certificate, and only it and this service are on its network) |
| `sync` | Rust (minimal image) | internal | secrets (read-only) | WebSocket on 8081 and `/healthz`, `/readyz`, `/metrics` on 9101, both TLS 1.3 with a client certificate of the callers' authority (the gateway, and the container's own `dl-sync healthcheck`); connects to PostgreSQL as the login role `datalab_sync_login`, a member of `datalab_sync`, with a client certificate and its password; reached only through the gateway's `/sync/v1/` route, which refuses a foreign `Origin`; no persistence of its own |
| `query` | Python + DuckDB | internal | storage | Sized by `DL_QUERY_MEMORY`, `DL_QUERY_WORKERS` |
| `worker` | Python | internal | storage | Also runs the scheduler (one leader by database lock) |
| `launcher` | Python | internal | container runtime socket | The only service with the socket; read-only root file system; TLS 1.3 with the client certificate `api/launcher-client` of its callers' authority; health check `python -m datalab_launcher.healthcheck`; Compose profile `sandbox`, which the operator tool always enables |
| `keycloak` | Keycloak + DataLab theme | internal | secrets (read-only); tmpfs for its data folder | Identity server; database `keycloak` in `postgres`, reached with TLS and a client certificate naming the `keycloak` role; only the `datalab` realm's paths under `/auth` (its pages, their resources, its console and that console's interface) are routed by the gateway, every other `/auth` path is not found; the console only for platform administrators; Compose profile `identity`, not started when `DL_AUTH_BUNDLED_IDP=false` |
| `migrate` | Python (the API image) | internal | secrets (read-only) | One-shot: applies the migrations as the schema owner, then exits; `api` starts after it |
| `postgres` | PostgreSQL | internal | pgdata | Two databases: `datalab` and `keycloak`, separate roles |
| `valkey` | Valkey | internal | — | No persistence |
| `egress-proxy` | Forward proxy | the sandboxes' networks, edge | — | Started only when the allow-list is not empty |
| sandboxes | Environment images | one internal network each | scratch (ephemeral) | Created by the launcher, not declared in the Compose file; a task sandbox has a network of its own with no route out, and the API service joined to it as `sandbox-api` |

The API and sync images are built without the test-only `scratch` document kind. The build
argument `DL_TEST_KINDS=scratch`, passed only by the installs of the stack tests (`datalab_common.
testing_stack`), keeps it until a real kind exists (#158, decision 20); each build checks that
the image serves no kind, or only `scratch`, as asked.

All images run as non-root with a read-only root file system (`NFR-SEC-032`): one DataLab
user (uid 10001) in every container, no capability, no privilege gain. The gateway listens on
unprivileged ports inside its container, published as 443 and 80.

The secrets volume holds one folder per service (`api`, `migrate`, `postgres`, `valkey`,
`gateway`, `keycloak`), and each service mounts only its own, read-only. Each folder has `tls/` with the
installation authority's root and the service's certificate, valid as server and client. The
gateway's certificate, and the API's health probe's, come from a second authority, of the API's
callers: the only certificates the API accepts. Both authorities' keys stay in the volume's
`authority/` folder, which no service mounts, so certificates can be renewed or issued to a
service added later. The API's folder also holds `keys/`: the master keys
(`keys/master/<id>.key` and `current`), the token signing key and the audit checkpoint key, and
`oidc_client_secret`, the secret of its client at the identity server, `admin_client_secret`, the
secret of its administration client `datalab-admin` (client credentials; its service account
holds `manage-users` and `view-users` of the `datalab` realm, for invitations), and
`valkey_password`, the password of Valkey, where it counts the rate limits. The identity server's
folder holds its database password, the password of its bootstrap administrator (in the `master`
realm, which nothing routes), the same two client secrets, and `smtp_password` when the mail
server needs one (`datalab install --smtp-password-file`).

The gateway's ports are published on IPv4 only: Docker relays IPv6 clients through a proxy that
hides their address, which would defeat the allowed client ranges.

## Installation

```
curl -fsSL <release>/datalab.tar.gz | tar xz && cd datalab     # or copy the offline archive
./datalab install
```

`datalab` is a small command-line tool shipped with the release. `install`:

1. Checks prerequisites: Docker Engine and Compose plugin versions, gVisor runtime (installs it or
   explains how), free disk space, GPU toolkit if a GPU is present.
2. Loads images from the offline archive if present, otherwise pulls signed images and verifies
   signatures (`NFR-SEC-031`).
3. Generates secrets: database passwords, service credentials, session signing key, the data
   encryption key (`NFR-SEC-035`). Writes them to the `secrets` volume with restrictive permissions.
4. Asks for the public host name; obtains a certificate automatically, or uses a provided one, or
   generates a self-signed one for offline use.
5. Starts the stack, runs migrations, creates the `datalab` realm and the API service's client in
   Keycloak (imported at its first start from the template in `images/keycloak/`), waits for
   health and for the realm to answer, prints the URL and, when it generated the secrets, the
   one-time setup code. The first visit creates the first administrator with that code. With `DL_AUTH_BUNDLED_IDP=false`, it first checks that `DL_OIDC_ISSUER`
   answers with a discovery document naming itself, and does not start Keycloak.

Other commands: `datalab status`, `upgrade`, `backup`, `restore`, `rotate-key`, `logs`, `doctor`,
`build-gpu-image`.

The release contains only open-source software
([ADR-0018](adr/0018-open-source-components-only.md)). `datalab build-gpu-image` is run by an
operator who has an NVIDIA GPU: it builds the GPU sandbox image locally, downloading the CUDA build
of PyTorch, which DataLab does not redistribute.

## Configuration

One file, `datalab.env`, documented variable by variable (`NFR-OPS-003`). Main groups:

| Group | Examples |
|---|---|
| Public address and TLS | `DL_HOSTNAME`, `DL_TLS_MODE` (`auto`, `provided`, `self-signed`; default `self-signed`), `DL_ACME_CA` (the internal ACME server's directory, for `auto`), `DL_INTERNAL_TLS` (default `on`: TLS 1.3 between services; `off` only for development and tests) |
| Authentication | `DL_AUTH_BUNDLED_IDP` (default `true`), `DL_OIDC_ISSUER` (default: the bundled Keycloak realm), `DL_OIDC_CLIENT_ID`, `DL_OIDC_GROUPS_CLAIM` |
| Resources | `DL_QUERY_MEMORY`, `DL_QUERY_WORKERS`, `DL_SANDBOX_DEFAULT_MEMORY`, `DL_GPU_ENABLED` |
| Limits | `DL_UPLOAD_MAX_BYTES` (default 5 GiB, `FR-PREP-001`), `DL_SESSION_IDLE_MINUTES` (default 480), `DL_SESSION_MAX_HOURS` (default 168), `DL_RECYCLE_BIN_DAYS` (default 30, `FR-VER-004`), `DL_RATE_LIMIT_SIGN_IN` (default 10), `DL_RATE_LIMIT_TOKEN` (default 600), `DL_RATE_LIMIT_SESSION` (default 1200), `DL_AUDIT_RETENTION_DAYS` |
| Network | `DL_ALLOWED_CLIENT_RANGES` (default: private ranges), `DL_TRUSTED_PROXIES`, `DL_OUTPUT_HOSTNAME`, `DL_EGRESS_ALLOW`, `DL_SMTP_URL`, `DL_PACKAGE_INDEX_URL`, `DL_CSP_REPORT_ONLY` (default `off`; **development only**: the content security policy is reported, not enforced, and the gateway warns at every start) |
| Storage | `DL_STORAGE_PATH`, `DL_PGDATA_PATH` |
| Metadata database | `DL_DATABASE_HOST`, `DL_DATABASE_PORT`, `DL_DATABASE_NAME`, `DL_DATABASE_USER` (the services' role, member of `datalab_app`; its password is the secret `database_password`), `DL_DATABASE_MIGRATION_USER` (owner of the schema; secret `database_migration_password`), `DL_DATABASE_POOL_SIZE`, `DL_DATABASE_POOL_MAX_OVERFLOW`, `DL_DATABASE_MIGRATE` (`auto`: the API service applies migrations at start with the migration role; `off`: `python -m datalab_api.db migrate` does) |
| Sandboxes | `DL_LAUNCHER_*` and `DL_SANDBOX_PORT`, below |
| Service | `DL_LOG_LEVEL` (default `info`), `DL_HTTP_PORT`, `DL_METRICS_PORT`, `DL_BIND_NAME` (the service's own name on the `internal` network, set by Compose to `api` and `launcher`; the HTTP and metrics listeners bind the address of that name and the loopback, never every interface, so that a sandbox network joined later gets no connection; no default, and a service whose name gives no address does not start; `loopback` is the opt-in to listen on the loopback only, outside a container, for development and tests), `DL_SECRETS_PATH`, `DL_CONFIG_FILE` (the file read when a variable is not in the environment) |

### Sandboxes

The operator tool enables the launcher and writes `DL_LAUNCHER_IMAGES` itself at every
`datalab install`, with the digests of the sandbox images it has just built, so that an upgrade
points the launcher at the new images; it also issues the launcher's certificates, to a new
installation and to one made before the launcher (an upgrade never replaces a secret). The other
settings have defaults that suit the Compose file; an operator changes only the first two.

| Variable | Read by | Default | Meaning |
|---|---|---|---|
| `DL_LAUNCHER_RUNTIME` | launcher | `gvisor` | `gvisor`: sandboxes run under `runsc`. `development`: the standard runtime with the default seccomp profile, weaker isolation; refused unless `DL_LAUNCHER_ALLOW_DEVELOPMENT=on`, and logged as a warning at every start. Never for production |
| `DL_LAUNCHER_ALLOW_DEVELOPMENT` | launcher | `off` | `on` lets the launcher run in development mode |
| `DL_LAUNCHER_IMAGES` | launcher, API service | written by `datalab install` | `base=<digest>,parser=<digest>`: the only images a sandbox may run, each by digest; any other image is refused |
| `DL_LAUNCHER_INSTALLATION` | launcher | the Compose project name | Every sandbox container and network is labelled `datalab.installation=<name>`, and every search of the launcher includes it: another installation on the same container engine, or a test run, never has its sandboxes reaped |
| `DL_LAUNCHER_API_CONTAINER` | launcher | `<project>-api-1` | The API service's container, which the launcher connects to each task sandbox's network under the alias `sandbox-api`, and disconnects when the sandbox ends |
| `DL_LAUNCHER_LISTENER_PORT` | launcher | `8090` | The port of the sandbox listener that a sandbox is told to call; the same as `DL_SANDBOX_PORT` |
| `DL_LAUNCHER_SOCKET` | launcher | `/var/run/docker.sock` | The container runtime's socket, which only the launcher mounts |
| `DL_LAUNCHER_STORAGE_VOLUME` | launcher | `<project>_storage` (set by the Compose file) | The container engine's volume that holds the file storage. A parser sandbox mounts from it, by sub-path, only the folders of one upload: the raw file read-only and an empty folder for the Parquet file and the report. Empty: no file can be parsed |
| `DL_SANDBOX_PORT` | API service | `8090` | The sandbox listener, on its own port; it must differ from `DL_HTTP_PORT` and `DL_METRICS_PORT` |
| `DL_LAUNCHER_URL` | API service | `https://launcher:8000` | The launcher, called over mutual TLS |

The launcher has the same `/healthz`, `/readyz` and `/metrics` as every service, and its container
has a health check, so that `datalab status` and `datalab install` wait for it. Its metric
`datalab_launcher_sandboxes` counts the sandboxes it owns. Without gVisor (`runsc`) on the host,
`datalab install` and `datalab doctor` warn, and no sandbox runs until the operator installs it.

Settings that administrators change at run time (quotas, environments, allowed destinations) are
stored in the database and edited in the administration screens; the file holds only what is
needed to start.

## Sizing

| Profile | CPU | Memory | Allocation |
|---|---|---|---|
| Minimum (evaluation) | 4 cores | 16 GB | query 4 GB, postgres 1 GB, keycloak 1 GB, services 2 GB, sandboxes 5 GB |
| Reference (`NFR-PERF`) | 16 cores | 64 GB | query 24 GB, postgres 4 GB, keycloak 1 GB, services 4 GB, sandboxes 27 GB |

`datalab install` proposes an allocation from the detected hardware.

## Observability

- **Health:** every service exposes `/healthz` (process alive) and `/readyz` (dependencies
  reachable); Compose health checks and `datalab status` use them (`NFR-OPS-004`).
- **Logs:** JSON lines on standard output with time, level, service, correlation id, user id (not
  email), message. Never data values, credentials or tokens.
- **Metrics:** Prometheus format on an internal port per service: request rates and durations,
  query durations and queue length, cache hit ratio, sandbox counts and resource use, job queue
  depth, sync connections. The sync service serves `dl_sync_connections`,
  `dl_sync_documents_loaded`, `dl_sync_updates_stored_total` and `dl_sync_refusals_total{code}` on its
  probe port (9101) over TLS, next to `/healthz` and `/readyz`; its logs are JSON lines with the
  service name `sync`, never a token or a document value.
- **Traces:** OpenTelemetry; the correlation id is created at the gateway and propagated to every
  service and into job records (`NFR-OPS-005`). Export is off by default and goes only to a
  collector configured by the operator.
- **Correlation id:** one per request, 32 lower-case hexadecimal digits. The gateway creates it
  (as a UUID, whose dashes the services drop) and sets `X-DL-Request-Id`, replacing any value a
  client sent; a service calling another passes
  its own. A service creates one when the header is absent or malformed. It is the `reference` of
  an error, so it is never taken from a client: a client's `traceparent` is honoured by carrying
  its trace into the traces, not by reusing its trace id, which many requests share.

## Backup and restore

`datalab backup <destination>` produces a consistent backup without stopping the service
(`NFR-REL-004`):

1. PostgreSQL base backup with continuous archiving of the write-ahead log (recovery point of
   minutes — `NFR-REL-005`). It covers both databases, so accounts and passwords held by Keycloak
   are restored together with DataLab's users.
2. File storage copied incrementally. Files are immutable, so copying after the database snapshot
   is consistent: every file the database refers to exists in the copy.
3. The `secrets` volume, encrypted with a passphrase given by the operator. Without the data
   encryption key, stored credentials cannot be decrypted.

The `audit` volume is not backed up: the anchor names the newest audit checkpoint, which a
restored database, older than the server it replaces, would never reach.

`datalab restore <source>` rebuilds a server from a backup. It verifies the restored audit chain
against its latest checkpoint, then rewrites the anchor from that checkpoint and records
`audit.verified`; a restored log that does not verify stops the restore. Continuous integration runs a backup
and a restore on every release candidate and compares the result.

Not backed up: Valkey, the result cache, exports, sandbox scratch space.

## Upgrade

`datalab upgrade <version>`:

1. Takes a backup.
2. Pulls or loads the new images and verifies signatures.
3. Stops services, runs database and document-format migrations, starts the new version.
4. Runs smoke checks. On failure, restores the previous images and the backup automatically.
5. Until the operator runs `datalab upgrade --confirm`, `datalab upgrade --rollback` returns to the
   previous version (`NFR-REL-006`).

Supported path: from any release of the previous minor version.

## Later: Kubernetes (R2)

The same images are deployed by a Helm chart (`NFR-OPS-007`). Differences: sandboxes are pods
created by a Kubernetes implementation of the launcher with a gVisor runtime class and network
policies; file storage is S3-compatible; `api` and `query` scale horizontally; `sync` routes
documents by id.
