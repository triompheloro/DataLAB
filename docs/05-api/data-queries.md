# Data queries

How any client asks for data. There are three request kinds
([query-engine.md](../02-architecture/query-engine.md)); all pass through the same security
rewriter and return the same result format.

| Endpoint | Request kind | Used by |
|---|---|---|
| `POST /api/v1/query/semantic` | Measures and fields of a data model or dataset | Visuals, pivot tables, sheet formulas over datasets, external tools (`FR-MODEL-022`) |
| `POST /api/v1/query/rows` | Rows of a dataset, a recipe step or a dataframe output | Dataset views, previews, grids, exports |
| `POST /api/v1/query/sql` | SQL text over datasets; needs the `code.run` capability in addition to `view` on every dataset read, because it runs user-written code | SQL cells, SQL code steps, the Python library |
| `POST /api/v1/query/batch` | Several of the above | A dashboard page |

## Common parts

### Field reference

```json
{ "dataset": "Sales", "column": "Region" }
{ "measure": "Total revenue" }
{ "hierarchy": "Calendar", "level": "Month" }
```

Names are the model's names; ids are accepted in their place (`"dataset_id"`, `"column_id"`,
`"measure_id"`) and are what saved documents store, so renames do not break them
(`FR-MODEL-019`).

### Filter

A filter is a tree. Leaves compare one field; nodes combine.

```json
{ "and": [
    { "field": { "dataset": "Sales", "column": "Region" }, "op": "in", "values": ["West", "North"] },
    { "field": { "dataset": "Sales", "column": "Amount" }, "op": "gt", "value": 100 },
    { "or": [
        { "field": { "dataset": "Calendar", "column": "Date" }, "op": "relative",
          "period": "month", "offset": -1, "count": 1 },
        { "expression": "[Priority] = \"High\"", "dataset": "Sales" }
    ] }
] }
```

| `op` | Operands | Meaning |
|---|---|---|
| `eq`, `ne`, `gt`, `ge`, `lt`, `le` | `value` | Comparison |
| `in`, `not_in` | `values` | Membership |
| `between` | `from`, `to`, optional `inclusive` (default both) | Range |
| `contains`, `starts_with`, `ends_with`, `matches` | `value`, optional `case_sensitive` | Text; `matches` is a regular expression |
| `is_empty`, `is_not_empty` | — | Empty means null or empty text |
| `relative` | `period` (`day`…`year`), `offset`, `count`, optional `to_date` | Relative dates, resolved in the request's time zone |
| `top`, `bottom` | `count`, `by` (a measure or field) | Top-N |

A leaf may instead be `{ "expression": "…", "dataset": "…" }`: a boolean expression in the
expression language. Filters on measures go in `having`.

### Options

```json
"options": {
  "time_zone": "Europe/Paris",
  "locale": "fr-FR",
  "timeout_seconds": 30,
  "cache": "use",
  "format": "arrow"
}
```

| Option | Values | Default |
|---|---|---|
| `time_zone` | IANA name; used for relative dates and date truncation | The user's setting |
| `timeout_seconds` | Up to the server limit | 30 interactive, 600 for exports and jobs |
| `cache` | `use`, `refresh` (compute and store), `bypass` | `use` |
| `format` | `arrow`, `json` | `arrow`; `json` only for results under 10,000 cells |

## Semantic query

```json
{
  "model_id": "0193…",
  "group_by": [
    { "field": { "dataset": "Calendar", "column": "Month" }, "as": "month" },
    { "field": { "dataset": "Sales", "column": "Region" } }
  ],
  "measures": [
    { "measure": "Total revenue" },
    { "expression": "DIVIDE([Total revenue], [Order count])", "as": "avg_basket", "format": "#,##0.00" },
    { "field": { "dataset": "Sales", "column": "Quantity" }, "aggregation": "sum", "as": "units" }
  ],
  "filters": { "and": [ … ] },
  "having": { "field": { "measure": "Total revenue" }, "op": "gt", "value": 0 },
  "order_by": [ { "by": "month" }, { "by": "Total revenue", "direction": "desc" } ],
  "limit": 1000,
  "offset": 0,
  "totals": ["grand", "month"],
  "pivot": { "columns": ["Region"] },
  "options": { }
}
```

| Field | Rule |
|---|---|
| `model_id` or `dataset_id` | One is required. A dataset alone is an implicit model with no relationship |
| `group_by` | Zero or more fields. Dates may carry `"grain": "year" \| "quarter" \| "month" \| "week" \| "day" \| "hour"`; numbers may carry `"bin": { "width": 10 }` or `{ "count": 20 }` |
| `measures` | A named measure, an inline expression evaluated as a measure, or a column with an `aggregation` (`sum`, `avg`, `min`, `max`, `count`, `count_distinct`, `median`) |
| `filters` | Applied before aggregation, to all measures; a measure's own filter modifications still apply (`FR-EXPR-005`) |
| `having` | Applied after aggregation |
| `limit` | Required, maximum 100,000 groups; larger breakdowns use a rows query on a published dataset |
| `totals` | `grand` and any `group_by` alias: extra result sets with the measures recomputed (not summed) at that level |
| `pivot` | Moves the listed group-by fields to columns; the result then has one column per measure and pivot value, described in the metadata |
| Joins | Never stated: derived from the model's relationships (`FR-MODEL-006`). An ambiguous or missing path is error `no_join_path` |

## Rows query

```json
{
  "source": { "dataset_id": "0193…", "version": "current" },
  "columns": ["OrderId", "Region", "Amount"],
  "filters": { … },
  "order_by": [ { "by": "Amount", "direction": "desc" } ],
  "window": { "offset": 2000000, "limit": 200 },
  "with_row_count": true,
  "profiles": ["Region", "Amount"],
  "options": { }
}
```

| `source` | Meaning |
|---|---|
| `{ "dataset_id", "version" }` | A published dataset; `version` is `current` or a number |
| `{ "recipe_id", "step_id", "sample" }` | The draft recipe after a step; `sample` is `first` (default, 10,000 rows), `random` or `full` (`FR-PREP-022`). The response adds the status of each step (`FR-PREP-024`) |
| `{ "notebook_id", "output_id" }` | A dataframe output kept by the kernel (`FR-NB-007`) |
| `{ "connection_id", "table" }` | A source table, for browsing before a recipe exists |
| `{ "upload_id" }` | A parsed upload |
| `{ "result_id" }` | The result of an earlier SQL query, for 10 minutes (see "SQL query") |

| Field | Rule |
|---|---|
| `window` | Required; `limit` at most 10,000 rows per request for display, unlimited in exports |
| `order_by` | Without it the order is the dataset's stored order, which is stable for a version |
| `with_row_count` | Adds the filtered row count to the metadata |
| `profiles` | Adds column profiles (`FR-PREP-025`) for the listed columns over the filtered rows |

## SQL query

```json
{
  "sql": "SELECT region, SUM(amount) AS revenue FROM sales WHERE order_date >= $start GROUP BY 1",
  "parameters": { "start": "2026-01-01" },
  "workspace_id": "0193…",
  "result": { "window": { "offset": 0, "limit": 1000 } },
  "options": { }
}
```

- Dialect: DuckDB's, restricted to `SELECT` and to an allow-list of functions.
- Table names are dataset names of the workspace (quoted if needed), or `"Folder/Dataset"`, or
  `dataset('id')`.
- Values are passed as named parameters, never by concatenation.
- The result of a SQL query can be re-queried by window without recomputation: the response
  metadata carries a `result_id` usable as a rows-query source for 10 minutes.

## Result

`Content-Type: application/vnd.apache.arrow.stream`. The stream's schema metadata holds a JSON
document under the key `datalab`:

```json
{
  "query_id": "…",
  "columns": [
    { "name": "month", "type": "date", "source": { "dataset": "Calendar", "column": "Month" },
      "display_name": "Month", "format": "mmm yyyy" },
    { "name": "Total revenue", "type": "decimal", "format": "#,##0 €", "role": "measure" }
  ],
  "row_count": 24,
  "total_row_count": 3412008,
  "truncated": false,
  "from_cache": true,
  "dataset_versions": { "0193…": 57 },
  "masked_columns": ["Email"],
  "depends_on_viewer": true,
  "totals": { "grand": { "offset": 24, "length": 1 } },
  "duration_ms": 41,
  "warnings": [ { "code": "sampled", "message": "Computed on the first 10,000 rows" } ]
}
```

| Field | Meaning |
|---|---|
| `columns[].type` | Logical type of the expression language ([expression-language.md](expression-language.md)); the Arrow physical type is fixed per logical type |
| `total_row_count` | Rows matching the filters, when asked or cheap |
| `masked_columns` | Sensitive columns returned as null for this caller |
| `depends_on_viewer` | True when row-level security or masking applied: the result must not be shown to another user or stored in a document |
| `totals` | Where each totals set is in the stream (appended record batches) |

With `format: "json"` the same metadata is returned with `"rows": [[…], …]`.

**Type mapping**

| Logical type | Arrow | JSON |
|---|---|---|
| `boolean` | Boolean | `true` / `false` |
| `integer` | Int64 | number, or string beyond 2^53 |
| `number` | Float64 | number |
| `decimal` | Decimal128(38, s) | string |
| `text` | Utf8 (dictionary-encoded when repetitive) | string |
| `date` | Date32 | `"2026-11-16"` |
| `datetime` | Timestamp(microsecond, UTC) | RFC 3339 string |
| `time` | Time64(microsecond) | `"09:30:00"` |
| `duration` | Duration(microsecond) | number of seconds |
| `list` of a type | List | array |
| empty | Null bit | `null` |

## Batch

A dashboard page sends all its visuals' queries in one request:

```json
{
  "shared_filters": { … },
  "queries": [
    { "id": "visual-a", "semantic": { … } },
    { "id": "visual-b", "rows": { … } }
  ]
}
```

The response is `multipart/mixed`, streamed: one part per query **in order of completion**, each
with a `X-DL-Query-Id` header and either an Arrow stream or a problem document. One failing query
does not fail the others. Identical queries in a batch are computed once.

## Errors

In addition to the common errors ([conventions.md](conventions.md)):

| `code` | Status | Meaning |
|---|---|---|
| `no_data_access` | 403 | The caller may open the document but not read this dataset (`FR-WS-035`) |
| `expression_invalid` | 422 | With positions |
| `no_join_path`, `ambiguous_join_path` | 422 | The model cannot relate the fields |
| `sensitive_column_not_allowed` | 422 | Filter, sort, group or join on a masked column |
| `sql_not_allowed` | 422 | Statement kind, function or table rejected by the guard; names the element |
| `step_failed` | 422 | Recipe preview: names the step; later steps are not evaluated |
| `query_timeout` | 422 | Time budget exceeded |
| `query_worker_lost` | 503 | The worker running the query died; retry |
| `query_too_large` | 422 | Memory budget or result limit exceeded, with advice (add a filter, aggregate) |
| `query_cancelled` | 409 | Cancelled by the user or by disconnection |
| `source_unavailable` | 503 | Live dataset or connection unreachable; the driver's message is included (`FR-PREP-005`) |
| `too_many_queries` | 429 | Per-user concurrency reached |

## Cancellation

`POST /api/v1/query/{query_id}/cancel`, or closing the connection. The `query_id` is chosen by the
client (a UUID in the request's `options.query_id`) so it can cancel before any answer.

## Export

```json
POST /api/v1/exports
{ "query": { "rows": { … } }, "format": "xlsx", "file_name": "orders", "neutralise_formulas": true }
```

Starts a job; requires `data.export`; formats `csv`, `xlsx`, `parquet`, `json`. The same query
contract is used, without a window limit, with the server export limits. Document exports (`pdf`,
`png`, `pptx` in R2) take `{ "document_id", "page", "filters" }` in place of `query`.

## Use from outside

An external tool with a personal token of scope `read` uses exactly these endpoints
(`FR-MODEL-022`). `GET /api/v1/models/{id}/fields` lists what can be asked. Requests may ask for
`format: "json"`; larger results need an Arrow reader, available in every major language.
