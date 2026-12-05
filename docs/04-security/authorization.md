# Authorisation

Who may do what, and how the server decides. Decision record:
[ADR-0014](../02-architecture/adr/0014-authorisation-in-the-query-path.md).

## Vocabulary

| Term | Meaning |
|---|---|
| Principal | A user or a group |
| Platform administrator | Flag on a user: manages the installation |
| Workspace role | `viewer`, `editor` or `administrator`, given to a principal in one workspace (`FR-WS-031`) |
| Object permission | `view`, `edit` or `manage`, given to a principal on a folder or an object (`FR-WS-032`). Each level includes the previous one |
| Capability | A separate right that a role or a grant does not imply by itself (`FR-WS-033`) |
| Security context | The server-side record of the caller used for every decision: user id, group ids, user attributes, platform flag, and, per workspace, role and capabilities |

## Workspace roles

| Action | Viewer | Editor | Workspace administrator |
|---|---|---|---|
| See published documents and datasets of the workspace | Yes | Yes | Yes |
| See drafts | No | Yes | Yes |
| Create, edit, publish, delete own and shared documents | No | Yes | Yes |
| Comment | Yes | Yes | Yes |
| Share an object they manage | — | Yes | Yes |
| Restore from the recycle bin | No | Own objects | All |
| Manage members, roles and capabilities | No | No | Yes |
| Define row-level security rules and sensitive columns | No | No | Yes |
| Manage schedules of others, see workspace audit and usage | No | No | Yes |
| Delete the workspace | No | No | Yes, with re-authentication |

A role gives a default object permission on everything in the workspace: viewer → `view` on
published versions, editor → `edit`, administrator → `manage`.

## Object permissions

| Level | Allows |
|---|---|
| `view` | Open the published version, query its data subject to the data rules below, comment |
| `edit` | Open and change the draft, publish, see version history |
| `manage` | Share, change permissions, move, delete, transfer ownership, schedule |

Rules:

1. **Deny unless granted.** There is no "deny" grant in R1; the effective level is the highest
   level given by any applicable source.
2. **Sources**, all combined: workspace role; grants on the object; grants on any ancestor folder
   (inherited, `FR-WS-032`); ownership (`manage`); a direct share to a user outside the workspace
   (`FR-WS-034`).
3. **Restricting below the role (`FR-WS-038`).** A folder or object can be marked *restricted*: workspace roles
   then give nothing on it and only explicit grants apply. Workspace administrators keep `manage`.
   This is how a private folder is made inside a shared workspace.
4. **Personal workspace:** only its owner has access; objects in it can still be shared one by one.
5. **Outside sharing** gives access to that one object only; the user does not see the workspace,
   its folders or its other objects.

## Capabilities

| Capability | Meaning | Default: viewer | Default: editor | Default: administrator |
|---|---|---|---|---|
| `connection.use` | Query through a given connection (granted per connection) | No | On grant | Yes |
| `data.export` | Download data as files, copy more than the visible rows | Yes | Yes | Yes |
| `data.sensitive` | See unmasked values of sensitive columns (granted per dataset) | No | No | On grant |
| `code.run` | Run Python or SQL code: notebook cells, code steps, Python expressions | No | Yes | Yes |
| `compute.gpu` | Start sandboxes with a GPU | No | No | On grant |
| `model.register` | Register a model version | No | Yes | Yes |
| `model.promote` | Change a model version's stage | No | No | Yes |
| `environment.build` | Build an environment with extra packages | No | No | Yes |
| `secret.manage` | Create and replace workspace secrets | No | No | Yes |

Workspace administrators change the defaults per role and grant capabilities to individual
principals. "On grant" means no role has it by default, not even administrators for data they were
not explicitly given: seeing sensitive values is a deliberate, audited grant.

## Platform administrators

A platform administrator manages users, groups, authentication, quotas, environments, network
destinations and platform settings, and reads the whole audit log.

**They have no implicit access to workspace data** (`NFR-SEC-041`). To open a workspace they are
not a member of, they use *Take administration of workspace*, which adds them as workspace
administrator, requires a written reason, is audited and notifies the workspace's administrators.

## Decision algorithm

Every API handler and every query goes through the same function:

```
decide(context, action, object) -> allow | deny(reason)

1. If the user is deactivated or the session or token is invalid: deny.
2. Resolve the object's workspace. If the object does not exist, or the caller has no access
   at all to it: deny as "not found" (never reveal existence).
3. level := highest of
     - role default, unless the object or an ancestor is restricted
     - grants on the object and its ancestor folders, to the user or any of their groups
     - manage, if the user owns the object
     - the level of a direct outside share
4. If the action needs a level higher than `level`: deny.
5. If the action needs a capability the context lacks for this workspace or object: deny.
6. If the caller is a token: the action must be within the token's scopes and bindings.
7. Allow, and write the audit event if the action is in the audit catalogue.
```

- The function lives in the `authz` module of the API service; no other module makes its own
  decision ([repository.md](../02-architecture/repository.md)).
- Permission data is cached per user for 30 seconds in Valkey; any change to a role, grant, group
  membership or user status invalidates the entries concerned at once.
- List and search endpoints filter in the database query with the same rules, so a page never
  contains an object the caller cannot open.
- The "who can access this" panel (`FR-WS-036`) shows, for each principal, the level and the
  source that gives it, computed by the same function.

### Decision details

Decided in issue #49:

| Rule | Behaviour |
|---|---|
| Security context | User id, group ids, platform flag, user attributes, the authentication (session or token id), a token's scopes and workspace binding, and the highest role per workspace (direct or through a group). Built only by `authz.service.context_for`; a deactivated or unknown user gets none |
| Platform flag with a token | Effective only if the user is a platform administrator now **and** the token has the `admin` scope; the scope alone gives nothing |
| Sources in R1 so far | Role default, grants on the target and its ancestor folders (to the user or their groups), ownership. Outside shares (WP-M7-02), restricted objects (WP-M7-03) and capabilities (WP-M7-01) are added by their work packages |
| Drafts | Reading or changing a draft is an `edit` action, so a viewer never sees one |
| Not found | No level at all, a deleted target or a target in a deleted folder, or a target outside a token's workspace: answered as "not found" (404) |
| Forbidden | Some level but too low, or a token without the action's scope: 403 |
| Token scope | A `view` action needs `read`, `edit` and `manage` actions need `write`, unless the action names `run` or `admin` |
| Refusals | An action whose event is in the audit catalogue records its refusal with outcome `denied` and the target's identifier and type only |
| Listing | `authz.service.visible(context, level)` is a condition of the listing query itself; tests check it agrees with the decision on every object |
| Cache | Decisions are cached within one request only. The 30-second Valkey cache above is added when a measured need appears, with its invalidation |

## Access to data

Having `view` on a document is not having access to its data. For each dataset scanned by a query,
the query service checks, in this order:

1. **Dataset permission** (`FR-WS-035`): the user has `view` on the dataset, or the dataset's owner
   has turned on *allow access through documents* and the query comes from a published document the
   user can view. Otherwise the visual shows "You do not have access to this data".
2. **Row-level security** (`FR-WS-040`…`-044`).
3. **Sensitive columns** (`FR-PREP-068`).

Free-form access (SQL cells, the client library, dataset views, exports of raw rows) always
requires `view` on the dataset itself; *access through documents* never applies to it.

### Row-level security

| Topic | Rule |
|---|---|
| Definition | On a dataset: a list of rules, each a boolean expression (`FR-EXPR`) and the principals it applies to |
| User attributes | `USEREMAIL()`, `USERGROUPS()`, `USERATTRIBUTE("name")` are replaced by literal values from the security context before execution (`FR-WS-041`). Attributes are set by administrators or mapped from identity provider claims; a user cannot edit their own |
| Combination | A user matched by several rules sees the union of their rows |
| No match | A dataset with at least one rule shows no rows to a user matched by none (`FR-WS-044`) |
| Missing user attribute | A rule that reads a user attribute the user does not have grants no row to that user, whatever the comparison (an empty attribute never equals an empty value) |
| Exempt principals | A rule with the expression `TRUE` gives full access; there is no implicit exemption for owners, editors or administrators |
| Propagation | Through data model relationships in filter direction (`FR-WS-043`) |
| Where applied | On every scan of the dataset, in the query plan, before joins, aggregation and caching ([query-engine.md](../02-architecture/query-engine.md)) |
| Live datasets | The filter is part of the SQL sent to the source |
| Authors | Editing the dataset's recipe requires `edit` on it, and the preview applies the editor's own rules: an editor never sees more in the editor than in a dashboard |
| Rule changes | Take effect on the next query; cached results cannot leak because the cache key includes the rewritten plan |
| Testing | The rule editor previews "rows visible to user X" (using view-as), and reports rules that match no principal |

### Sensitive columns

A user without `data.sensitive` for the dataset receives null for the column, cannot filter, sort,
group or join on it, and cannot use it in a measure. The column's name and type remain visible.
Calculated columns and derived datasets inherit the flag from any sensitive column they use.

### Derived data

A dataset produced from secured data (rules or sensitive columns) by a recipe, a notebook write or
a batch prediction is created private to its author and flagged *derived from secured data*
(`FR-WS-046`). It stays private until a workspace administrator defines its rules or declares that
none are needed; that decision is audited. Lineage carries the flag downstream.

## Running code, jobs and shared kernels

| Situation | Whose rights apply |
|---|---|
| A viewer opens a dashboard | The viewer's |
| An editor previews a recipe step | The editor's |
| A cell is run in a shared notebook | The user who ran the cell ([sandbox.md](../02-architecture/sandbox.md)) |
| A scheduled refresh, notebook run or batch prediction | The schedule's owner (`FR-WS-061`) |
| An extract is built | The owner of the refresh; row-level security is **not** baked into the extract — it holds all rows the owner can read and rules are applied at query time. An owner restricted by rules on a source dataset therefore produces a derived, private dataset |
| View as another user (`FR-WS-037`) | The target user's, read-only; every write is refused |

## Administration API

Every operation is available through the API with the same decisions (`FR-WS-081`). There is no
administrative back door: the `datalab` operator tool acts on the host (files, containers,
database maintenance) and its use is recorded in the host's logs and, for `doctor --reset-admin`,
in the audit log.

## Verification

- **Authorisation matrix test:** a generated test calls every API endpoint as each of: anonymous,
  outside user, viewer, editor, workspace administrator of another workspace, workspace
  administrator, platform administrator; with a session and with tokens of each scope. Expected
  results come from a table kept beside the endpoint definitions; an endpoint missing from the
  table fails the build. The table is `tests/security/test_authz_matrix.py`; each operation
  declares its requirement and token scope (`x-datalab-requires`, `x-datalab-scope` in the
  OpenAPI), and the application does not start while an `/api/` route declares nothing (#49,
  decisions 10 and 11).
- **Row-level security suite:** for each access path (dashboard, sheet formula, dataset view, SQL
  cell, client library, export, API, batch prediction, cache hit, live dataset), two users with
  different rules must receive different, correct rows.
- **Property test:** for random plans over secured datasets, every scan of a secured dataset in the
  final SQL is under its filter.
