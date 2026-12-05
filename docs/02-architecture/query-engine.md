# Query engine

The query service answers every request for data. This page specifies how extracts are built, how
a request becomes SQL, how security is injected, and how graphical steps turn into code and back.

## Principles

1. **One choke point.** Only the query service reads data files and source databases. Every other
   component, including sandboxes, asks it for data and passes a security context.
2. **Queries, not data.** Clients send a description of what they want and receive only the rows
   or aggregates to display, as Arrow record batches.
3. **Plans, not strings.** Internally a query is a typed relational plan. SQL text is produced at
   the last moment, by one generator. Security is applied to the plan, not to text.

## Extracts

| Topic | Design |
|---|---|
| Format | Parquet, compressed with Zstandard, row groups of about 1 million rows (128,000 where a worker has less than 400 MB per thread, a value measured sufficient at 20 million rows only), column statistics enabled, a dense increasing `id` column in file order, no sort order |
| Build | The recipe's plan is executed by DuckDB reading from the connector's Arrow stream (or pushed down to the source — see below) and written with `COPY … TO` into a new version directory |
| Atomicity | New directory, then one metadata transaction switches the current version (`FR-PREP-063`) |
| Incremental refresh | The new version hard-links unchanged files of the previous one and adds files for new rows (`FR-PREP-065`) |
| Live datasets | No extract: the plan is translated to the source's SQL dialect on each query (`FR-PREP-061`) |
| Statistics | Row count, per-column distinct count, minimum, maximum and null count are stored with the version; they feed column profiles and the planner |

### Connectors

A connector is a plug-in (`FR-PREP-011`) that implements:

```
describe()                      -> schemas, tables, columns, types
capabilities()                  -> SQL dialect name, supported pushdown features
read(query_or_table, columns)   -> Arrow record batch stream
test()                          -> ok or driver error
```

Connectors run inside the query service's connector workers. File connectors (CSV, Excel, JSON)
are different: uploaded files are parsed in a task sandbox into Parquet first (`NFR-SEC-009`), so
the query service only ever reads Parquet.

### Pushdown

For a recipe on a single SQL connection, the leading steps that the source dialect supports are
translated to one source query (`FR-PREP-027`); remaining steps run in DuckDB on the result.
SQLGlot performs the dialect translation. The pushed query is shown to the user on request.

## Query path

There are three kinds of request. All end in the same executor.

| Request | Sent by | Content |
|---|---|---|
| **Semantic query** | Dashboard visuals, pivot tables, sheet formulas over datasets, client library, API (`FR-MODEL-022`) | Model id, fields to group by, measures, filters, sort, limit, window |
| **Rows query** | Dataset views, recipe previews, dataframe outputs, exports | Dataset or recipe step, columns, filters, sort, row window |
| **SQL query** | SQL cells, SQL code steps | SQL text referring to datasets by name |

```mermaid
flowchart TD
    A[Semantic query] --> P[Planner]
    B[Rows query] --> P
    C[SQL query] --> G[User SQL guard]
    P --> R[Relational plan]
    G --> R
    R --> S[Security rewriter]
    S --> K{In result cache?}
    K -->|yes| OUT[Arrow result]
    K -->|no| GEN[SQL generator]
    GEN --> EX[Executor: DuckDB]
    EX --> OUT
    EX --> CACHE[(Result cache)]
```

### Planner

For a semantic query the planner:

1. Resolves fields and measures in the published data model.
2. Compiles each measure's expression to a relational expression (Rust core, `dl-expr`).
3. Finds the join path along active relationships (`FR-MODEL-006`); fails with a clear error if
   none or several exist.
4. Builds one plan per group of measures that share the same filter context. Measures with
   modified filters (`FR-EXPR-005`) become separate sub-plans joined on the group-by keys.
5. Applies filters as early as possible and requests only the needed columns. A rows query never
   uses `SELECT *` on an extract: a grid asks for the columns it shows.

### User SQL guard

User-written SQL is parsed (SQLGlot, DuckDB dialect) and:

- Each table reference is resolved to a dataset the user may read; unknown names are errors.
- Only `SELECT` statements are accepted (including common table expressions).
- Functions that read files, the network or configuration are rejected by an allow-list of
  functions, not a deny-list.
- The parsed tree is converted to a relational plan, so the security rewriter treats it exactly
  like the other request kinds.

The DuckDB connections used for user SQL are additionally locked down: external access disabled,
configuration locked, extensions not loadable. This is a second barrier, not the first.

### Security rewriter

Input: a plan and the security context (user id, groups, attributes, capabilities).

For every dataset scan in the plan:

1. **Row-level security** (`FR-WS-040`…`-044`): if the dataset has rules, replace the scan with
   `Filter(scan, rule_1 OR rule_2 …)` using the rules whose principals include the user or their
   groups; if none match, replace it with an empty relation. User attribute functions are
   substituted with literal values from the context.
2. **Sensitive columns** (`FR-PREP-068`): if the user lacks the capability, references to
   sensitive columns are replaced by a null literal of the same type, and filters or joins on
   those columns are rejected.
3. **Access check:** if the user has no view permission on the dataset and access through
   documents does not apply, the request fails.

Because the rewrite is on scans, it holds whatever is built on top: joins, measures, user SQL.
Rules propagate along relationships (`FR-WS-043`) because a filtered scan filters the joined result.

### Executor

- A pool of worker processes, each with its own DuckDB instance, a memory limit and a temporary
  directory for spilling (`NFR-PERF-013`). Measured on 20 to 40 million rows (spike S1): no more
  than six threads per process, a memory limit of at least 400 MB per thread (250 MB was not
  enough), and a spill allowance of at least 2 GB per process (1 GB was not enough for a dashboard
  page). Plan for the observed per-process overhead (up to about 0.45 GiB) in the machine's
  memory budget. Each worker has its own spill directory. A query that fails for memory or spill
  returns the engine's error translated into a message that names the cause and the action, and
  the worker continues. These figures are to be confirmed on the reference server and at 100
  million rows.
- The queries of one dashboard page are admitted as one unit; the per-user limit counts running queries (default 3, always below the pool size) and a unit larger than the free capacity runs in parts. Waiting queries per user are capped (default 64). Results are sent to the caller with flow control (a bounded buffer); a result nobody reads is cancelled as abandoned, and a result over the size limit (default 1 GiB) fails as `query_too_large`. Callers read the results of a group concurrently.
- Each query has a time budget and can be cancelled; cancellation is propagated when the client
  disconnects or the user presses cancel (`NFR-USE-007`).
- Admission control: interactive queries have priority over refreshes and exports; a per-user
  concurrency limit prevents one user from taking all workers.
- Results larger than a threshold are streamed and paged; the browser asks for windows of rows
  (`NFR-PERF-006`).

### Result cache

- Key: hash of the secured plan + versions of all datasets it reads. Because the plan is hashed
  *after* the security rewrite, two users with different visible rows can never share an entry
  (`FR-WS-045`), while users with identical rules do.
- Small results live in Valkey; large ones as Arrow files on disk. The cache is part of how
  `NFR-PERF-003` and `-004` are met at the reference size: a hit costs milliseconds, a miss at 40
  million rows costs 2 to 16 s with 20 users without pause (spike S1). A dashboard is warmed
  after each extract version is created.
- Entries are invalidated naturally when a dataset version changes. Live datasets are cached for a
  short time set per dataset (default 0 s).

## Expression language

Implemented once in the Rust crate `dl-expr` (see [ADR-0008](adr/0008-expression-language.md)).

```mermaid
flowchart LR
    T[Expression text] --> L[Lexer and parser] --> AST[Syntax tree]
    AST --> TC[Type checker<br/>with model schema] --> TA[Typed tree]
    TA --> RC[Relational compiler] --> RE[Relational expression<br/>for the planner]
    TA --> EV[Scalar evaluator] --> V[Value<br/>sheet cells]
```

| Context | Path used |
|---|---|
| Calculated column, measure, filter, row-level security rule | Relational compiler → planner → DuckDB |
| Free-grid sheet cell without dataset reference | Scalar evaluator in the browser (WASM) |
| Free-grid sheet cell referring to a dataset or measure (`FR-SHEET-022`) | The dataset part is sent as a semantic query; the returned value feeds the scalar evaluator |
| Editor completion, signature help, error positions | Parser and type checker in the browser (WASM) |

**Alternative languages (`FR-EXPR-007`).**

- **SQL expression:** parsed with SQLGlot, validated against the allow-list, and converted to the
  same relational expression. No sandbox needed.
- **Python (pandas style):** cannot be compiled to SQL in general. A Python calculated column is
  evaluated when the extract is built, in a task sandbox, and stored as a real column. A Python
  measure is evaluated at query time: the query service computes the measure's input rows (after
  security and filters, with only the referenced columns), streams them to a pooled task sandbox,
  and receives one value per group. The editor warns that Python measures are slower and limits
  their input to a configurable number of rows (default 5 million) with a clear error beyond it.

The same result everywhere (`FR-EXPR-008`) follows from every module using the semantic query
interface; no module computes measures on its own.

## Step model and generated code

A recipe, a notebook graphical cell and a machine learning preprocessing step are all stored as a
**step**: `{ type, type_version, params, inputs, output }` with a schema per step type.

```mermaid
flowchart LR
    F[Form] <--> M[Step model<br/>type + params]
    M -->|generate| C[Code<br/>SQL or Python]
    C -->|parse and match| M
    M -->|compile| P[Relational plan<br/>recipes]
    C -->|execute| K[Kernel<br/>notebooks, ML]
```

Each step type is defined by one module that provides:

| Part | Purpose |
|---|---|
| Parameter schema | Validates the form and the stored step |
| Form description | Declarative: fields, pickers, visibility rules; rendered by a generic form component |
| Generator | `params → code`, deterministic, formatted by a fixed formatter (`FR-CODE-002`, `-003`) |
| Matcher | `code → params` or "no match" (`FR-CODE-005`, `-006`) |
| Plan builder (SQL steps) | `params → relational plan node` |
| Effect summary | The one-line "what changed" shown under the step |

**Matching** works on the syntax tree, not on text: SQL through SQLGlot, Python through the
standard `ast` module. The matcher normalises the tree (formatting, quoting, argument order where
irrelevant) and compares it with the shape the generator produces. A property test for every step
type asserts `match(generate(p)) == p` for random valid parameters.

**Execution differs by target.** In recipes, graphical steps execute through the plan builder (so
security and pushdown apply) and the generated SQL is the faithful display of that plan; a code
step's SQL goes through the user SQL guard. In notebooks and machine learning, the generated Python
is exactly what the kernel runs.

**Script export (`FR-CODE-008`)** concatenates the generated code of all steps with the imports it
needs and replaces DataLab dataset access by documented client library calls.
