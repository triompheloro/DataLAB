# Chart specification

One declarative format describes every chart in DataLab: dashboard visuals, sheet charts, notebook
chart cells and machine learning diagnostic charts (`FR-DASH-020`, `FR-SHEET-045`, `FR-NB-023`).
`packages/charts` owns its JSON Schema and renders it with ECharts; no other code talks to the
chart library ([ADR-0006](../02-architecture/adr/0006-react-frontend.md)).

The specification says **what** to show. It contains no data and no rendering-library option, so
the rendering library can change and a chart can be re-rendered on the server for exports.

## Structure

```json
{
  "spec_version": 1,
  "type": "bar",
  "variant": "stacked",
  "data": { "model_id": "0193…" },
  "roles": {
    "x": [ { "field": { "dataset": "Calendar", "column": "Month" }, "grain": "month" } ],
    "y": [ { "measure": "Total revenue" } ],
    "series": [ { "field": { "dataset": "Sales", "column": "Region" } } ],
    "tooltip": [ { "measure": "Order count" } ],
    "small_multiples": []
  },
  "filters": null,
  "sort": [ { "by": "x", "direction": "asc" } ],
  "top_n": null,
  "title": { "text": "Revenue by month", "show": true },
  "axes": {
    "x": { "title": null, "labels": "auto" },
    "y": { "title": "Revenue", "scale": "linear", "min": 0, "max": null, "format": "#,##0 €" }
  },
  "legend": { "show": true, "position": "top" },
  "labels": { "show": false, "format": null },
  "reference_lines": [ { "axis": "y", "value": { "measure": "Target" }, "label": "Target" } ],
  "colors": { "palette": "default", "overrides": { "West": "accent-2" } },
  "interactions": { "cross_filter": true, "drill": { "hierarchy": "Calendar" } },
  "alt_text": "Stacked bars of monthly revenue by region"
}
```

| Part | Rule |
|---|---|
| `data` | One of: `{ "model_id" }`, `{ "dataset_id" }` (dashboards, sheets); `{ "dataframe": "df" }` (notebooks: a kernel variable); `{ "range": "Tab!A1:D20", "header": true }` (sheet cells); `{ "inline": { "columns": […], "rows": […] } }` (small static data, machine learning pages) |
| `roles` | Field assignments, using the field references and aggregations of [data-queries.md](data-queries.md). The roles available depend on the type (table below) |
| `filters` | A filter tree applied to this chart only, in addition to page and dashboard filters |
| `sort`, `top_n` | By a role or a measure; `top_n: { "count": 10, "by": …, "others": true }` groups the rest as "Others" |
| `axes.*.scale` | `linear`, `log`, `time`, `category` |
| `colors` | A palette name of the theme, and optional overrides by series value using palette tokens — never raw colour codes, so themes and dark mode apply ([design-system.md](../03-ux/design-system.md)) |
| `interactions` | Whether selection filters other visuals, drill-down hierarchy, drill-through target |
| `alt_text` | Required for publishing a dashboard; a default is generated from the roles (`FR-DASH-024`) |
| Formats | Excel-compatible format codes (`FR-SHEET-040`); default from the model (`FR-MODEL-014`) |

Every chart also supports, with the same fields: `title`, `labels`, `legend`, `reference_lines`,
number formats, `small_multiples` (`FR-DASH-021`).

## From specification to pixels

```mermaid
flowchart LR
    S[Chart specification] --> Q[Query builder]
    Q -->|semantic or rows query| API[Query API]
    API -->|Arrow result| R[Renderer]
    S --> R
    T[Theme and density tokens] --> R
    R --> E[ECharts options]
    R --> A[Accessible table view]
```

- **Query builder** (in `packages/charts`, pure function): specification + surrounding filters →
  one query of [data-queries.md](data-queries.md). The same function runs on the server for
  exports and scheduled deliveries, so they show the same numbers.
- For `dataframe` data in notebooks, the generated Python cell computes the aggregated table in
  the kernel and displays it with the specification:
  `dl.display.chart(spec, data=aggregated)`; the browser renders it with the same renderer.
- **Renderer**: specification + result + theme → ECharts options. Limits protect the browser: at
  most 5,000 marks for bars and lines per series, 50,000 points for scatter (sampled beyond, with
  a visible notice), 200 series.

## Chart types (R1)

| `type` | `variant` | Roles |
|---|---|---|
| `bar` | `clustered` (default), `stacked`, `stacked_100`; `orientation`: `vertical` (column) or `horizontal` | `x`, `y` (1…n), `series`, `tooltip`, `small_multiples` |
| `line` | `straight`, `smooth`, `step` | `x`, `y` (1…n), `series`, `tooltip`, `small_multiples` |
| `area` | `overlaid`, `stacked`, `stacked_100` | as `line` |
| `combo` | — | `x`, `y_bars`, `y_lines`, `series`; optional second axis |
| `pie` | `pie`, `donut` | `category`, `value`, `tooltip` |
| `scatter` | `scatter`, `bubble` | `x`, `y`, `size`, `color`, `detail`, `tooltip` |
| `histogram` | — | `value`, `bins`, `series` |
| `box_plot` | — | `category`, `value` |
| `heat_map` | — | `x`, `y`, `value` |
| `treemap` | — | `groups` (1…n levels), `value`, `color` |
| `funnel` | — | `stage`, `value` |
| `waterfall` | — | `category`, `value`, `breakdown` |
| `gauge` | — | `value`, `minimum`, `maximum`, `target` |
| `card` | `value`, `comparison` | `value`, `comparison`, `trend` |
| `table` | — | `columns` (fields and measures), with paging over all rows |
| `pivot_table` | — | `rows`, `columns`, `values`, with expand and collapse |

Additional keys for tables and pivot tables (`FR-DASH-022`): `conditional_formats` (rules, colour
scales, data bars, icons — the same model as sheets, `FR-SHEET-042`), `totals`, `column_widths`,
`page_size`.

Machine learning diagnostic charts (confusion matrix, ROC curve, residuals, feature importance,
learning curves, explained variance) are produced as specifications of these types with `inline`
data or run metrics as data, plus two specialised types: `confusion_matrix` and `curve`.

Map visuals, trend lines and custom visuals are R2 (`FR-DASH-025`…`-027`); the `type` field is an
open enumeration so they can be added without a new version.

## Dashboard visual

A dashboard stores each visual as a chart specification plus placement
([file-format.md](file-format.md)):

```json
{
  "id": "v_2k9d0a",
  "kind": "chart",
  "layout": { "x": 0, "y": 0, "w": 6, "h": 4, "z": 1 },
  "narrow_layout": { "order": 2, "h": 4 },
  "spec": { "spec_version": 1, "type": "bar", "…": "…" }
}
```

Other `kind` values: `text`, `image`, `shape`, `button`, `filter` (a filter control bound to a
field), `notebook_output` (`FR-DASH-028`: `{ "notebook_id", "cell_id" }`, shown from the stored
output of the published notebook).

## Versioning

`spec_version` increases only for breaking changes; `packages/charts` migrates older
specifications on load and the file format stores the version. Unknown keys are preserved, so a
document edited by a newer release is not damaged by an older editor during an upgrade rollback.
