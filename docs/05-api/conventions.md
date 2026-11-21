# API conventions

Binding for every endpoint of the HTTP API. A lint of the generated OpenAPI file checks the rules
marked ✔.

## Addresses and versions

| Rule | |
|---|---|
| Base path | `/api/v1` ✔ |
| Other listeners | `/sync/v1` and `/kernels/v1` (WebSocket, [realtime.md](realtime.md)); `/sandbox/v1` (sandbox network only, [client-python.md](client-python.md)); `/auth` (identity server pages) |
| Versioning | The major version is in the path. Within `v1`, changes are additive: new endpoints, new optional request fields, new response fields, new enum values where the field is documented as open. Clients must ignore unknown response fields (`NFR-MNT-005`) |
| Deprecation | A deprecated operation keeps working for at least two minor releases and answers with a `Deprecation` header and a link to its replacement |
| Server version | `GET /api/v1/meta` returns the product version, API version and enabled features; no authentication, no sensitive detail |

## Naming

| Rule | |
|---|---|
| Paths | Lower case, plural nouns, hyphens: `/registered-models/{id}/versions` ✔ |
| Nesting | At most one level of nesting, and only for parts that cannot exist alone (`/datasets/{id}/refreshes`). Everything else is addressed by its own id ✔ |
| Actions that are not create, read, update or delete | `POST` on a verb sub-path: `/documents/{id}/publish`, `/jobs/{id}/cancel` ✔ |
| JSON fields | `snake_case` ✔ |
| Identifiers | UUID strings. The client never chooses an identifier except element ids inside documents |
| Enumerations | Lower-case strings: `"one_to_many"` |
| Dates and times | RFC 3339 in UTC with `Z`: `"2026-11-16T09:30:00Z"`. Dates alone: `"2026-11-16"`. Durations in seconds as numbers, with the unit in the name: `timeout_seconds` ✔ |
| Numbers | JSON numbers for values up to 2^53; larger integers and decimals as strings in fields documented so |
| Absent values | An optional field with no value is omitted in responses; `null` in a `PATCH` clears it |
| Language | Field names and enum values are English. Messages follow `Accept-Language` (`en`, `fr`) |

## Methods and status codes

| Method | Use | Success |
|---|---|---|
| `GET` | Read. Never changes state | 200 |
| `POST` on a collection | Create | 201 with the resource and a `Location` header |
| `POST` on an action | Perform | 200 with a result, 202 with a job (long operations), or 204 |
| `PATCH` | Partial update, JSON Merge Patch semantics | 200 with the resource |
| `PUT` | Replace a whole sub-resource whose identity is the path (a permission set, a secret value) | 200 or 204 |
| `DELETE` | Delete (objects go to the recycle bin) | 204 |

| Status | Meaning |
|---|---|
| 400 | Malformed request: invalid JSON, unknown field, wrong type, nesting deeper than 32 levels (`too_deep`, #70) |
| 401 | No valid session or token |
| 403 | Authenticated, the object is visible to the caller, but the action is not allowed |
| 404 | Does not exist, **or the caller may not know it exists** ([authorization.md](../04-security/authorization.md)) |
| 409 | Conflict with current state: name already used, version precondition failed, object in use |
| 412 | `If-Match` precondition failed |
| 413 | Body or upload too large (JSON bodies: 1 MB) |
| 415 | A request body that is not `application/json` (`unsupported_media_type`, #70) |
| 422 | Well-formed but invalid: a rule of the domain is broken (expression error, step error, quota) |
| 429 | Rate limit; `Retry-After` gives the seconds to wait |
| 500 | Server fault; the response carries only a reference code |
| 503 | A dependency is unavailable or the service is starting; `Retry-After` when known |

## Authentication

| Caller | How |
|---|---|
| Browser | Session cookie; state-changing requests also send `X-DL-CSRF` ([authentication.md](../04-security/authentication.md)) |
| Scripts and external tools | `Authorization: Bearer dlp_…` (personal API token) |
| Sandboxes | `Authorization: Bearer <sandbox token>` on `/sandbox/v1` only |

Each operation in the generated OpenAPI declares the token scope it needs (`read`, `write`, `run`,
`admin`) ✔.

## Errors

Every error response is `application/problem+json` (RFC 9457) with DataLab extensions ✔:

```json
{
  "type": "https://datalab.invalid/errors/expression-invalid",
  "title": "The expression is not valid",
  "status": 422,
  "code": "expression_invalid",
  "detail": "Unknown column [Amout] in dataset Sales. Did you mean [Amount]?",
  "reference": "4bf92f3577b34da6a3ce929d0e0e4736",
  "errors": [
    { "path": "/measures/0/expression", "code": "unknown_column",
      "message": "Unknown column [Amout]", "position": { "start": 4, "end": 11 } }
  ]
}
```

| Field | Rule |
|---|---|
| `code` | Stable machine-readable identifier in `snake_case`; clients branch on it, never on text. The list of codes is generated into the OpenAPI file |
| `title`, `detail` | Translated, plain language, with a suggested action where one exists (`NFR-REL-007`) |
| `reference` | Present on every error; equals the correlation id in logs: one per request, 32 lower-case hexadecimal digits |
| `errors` | For 400 and 422: one entry per problem, with a JSON Pointer to the field and, for code and expressions, a character range |
| `type` | A stable identifier of the error kind; it is not fetched |
| Never included | Stack traces, SQL, file paths, internal host names, data values |

## Collections

**Pagination** is by cursor ✔:

```
GET /api/v1/objects?workspace_id=…&limit=50&cursor=eyJ…

{ "items": [ … ], "next_cursor": "eyJ…", "total_estimate": 1240 }
```

| Rule | |
|---|---|
| `limit` | Default 50, maximum 500 |
| `next_cursor` | Opaque; absent on the last page |
| `total_estimate` | Optional; exact totals are given only where cheap |
| Order | Stable; default documented per collection; `sort=field` or `sort=-field` where offered |
| Filtering | Query parameters named after fields (`type=dashboard`, `owner_id=…`); several values separated by commas mean "any of"; `q=` is free-text search |
| Field selection | `fields=id,name` on large resources that document it |
| Expansion | `expand=owner,permissions` embeds related resources that are otherwise ids |

Data rows are not paged this way: see [data-queries.md](data-queries.md).

## Concurrency

| Rule | |
|---|---|
| Metadata resources | Carry an `etag`. `PATCH`, `PUT` and `DELETE` accept `If-Match`; when sent and stale, the answer is 412 (problem JSON, `precondition_failed`) whose `ETag` header gives the current version, which a `GET` reads (#57). The browser always sends it |
| Document content | Not edited through the HTTP API in the browser: it goes through the sync channel. Scripts replace a draft with `PUT /documents/{id}/content`, which is applied as one change and merges like any other edit |
| Idempotency | `POST` requests that create or start something accept an `Idempotency-Key` header (any unique string, kept 24 hours); a repeat returns the first answer. The Python library sends one on retries |

## Long operations

Anything that may take more than a few seconds is a **job** (`NFR-USE-007`):

```
POST /api/v1/datasets/{id}/refresh        →  202
{ "job": { "id": "…", "type": "dataset_refresh", "status": "queued", … } }
```

| Rule | |
|---|---|
| Status | `queued`, `running`, `succeeded`, `failed`, `cancelled`, `suspended` |
| Progress | `progress` (0…1 when known), `stage` (translated label), `started_at`, `ended_at` |
| Following | `GET /jobs/{id}`, or the server event stream ([realtime.md](realtime.md)) |
| Result | `result` holds links to what was produced (a dataset version, an export file, a run) |
| Failure | `error` is a problem object as above |
| Cancel | `POST /jobs/{id}/cancel` |
| Waiting | `GET /jobs/{id}?wait_seconds=30` holds the request until the job changes state or the time passes |

## Content types

| Content | Type |
|---|---|
| Requests and responses | `application/json; charset=utf-8` |
| Errors | `application/problem+json` |
| Data rows | `application/vnd.apache.arrow.stream`; `application/json` on request for small results ([data-queries.md](data-queries.md)) |
| Uploads | Resumable, in parts: `POST /uploads` → `PUT /uploads/{id}/parts/{n}` → `POST /uploads/{id}/complete` |
| Downloads | The answer redirects to a single-use, short-lived link served with `Content-Disposition: attachment` |
| Event stream | `text/event-stream` |

## Headers

| Header | Direction | Use |
|---|---|---|
| `X-DL-Request-Id` | Response | Correlation id of the request (`NFR-OPS-005`); a client-sent `traceparent` is honoured by continuing its trace ([deployment.md](../02-architecture/deployment.md#observability)) |
| `X-DL-CSRF` | Request | Browser, state-changing requests |
| `Idempotency-Key` | Request | See above |
| `If-Match` / `ETag` | Both | Concurrency |
| `RateLimit-Limit`, `RateLimit-Remaining`, `RateLimit-Reset`, `Retry-After` | Response | Rate limits |
| `Accept-Language` | Request | Language of messages |
| `X-DL-View-As` | Request | User id for view-as; accepted only from administrators and only on `GET` and query endpoints (`FR-WS-037`) |

## Resource shape

Every catalogue object shares one envelope; kind-specific parts are added beside it:

```json
{
  "id": "0193a1f2-…",
  "type": "dashboard",
  "workspace_id": "…",
  "folder_id": "…",
  "name": "Q3 overview",
  "description": "",
  "tags": ["sales"],
  "owner_id": "…",
  "created_at": "2026-10-02T08:11:00Z",
  "updated_at": "2026-11-16T09:30:00Z",
  "etag": "W/\"41\"",
  "my_permission": "edit",
  "my_capabilities": ["data.export"],
  "state": { "published_version": 12, "has_unpublished_changes": true }
}
```

`my_permission` and `my_capabilities` let the interface hide what the server would refuse; they
are information, never a decision (`FR-WS-030`).

## Rules for adding an endpoint

1. It has a line in [resources.md](resources.md), with the permission it requires and its audit
   event; state-changing endpoints without an audit event fail the build
   ([audit.md](../04-security/audit.md)).
2. It has a row in the authorisation matrix test.
3. Request and response types are separate, reject unknown fields, and bound every string and list.
4. It cites the requirement identifiers it implements in its OpenAPI description.
5. It is available to the interface and to tokens alike: no endpoint is reserved to the browser
   (`FR-WS-081`), except the sign-in redirects.
