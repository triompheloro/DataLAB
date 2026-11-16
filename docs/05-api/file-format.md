# Document file format

Every DataLab document can be exported to, and imported from, a **folder of text files**
(`FR-VER-005`): YAML for structure, separate files for code. The format is meant for Git (readable
differences, one change touches one file), for moving documents between deployments
(`FR-WS-083`), and for reading and editing with ordinary tools.

It is a public, versioned contract (`NFR-MNT-006`), produced and read by the crate `dl-doc` from
the document's materialised form ([collaboration.md](../02-architecture/collaboration.md)).

## Principles

| Principle | Rule |
|---|---|
| Deterministic | Exporting the same document twice gives byte-identical files: fixed key order, fixed indentation (2 spaces), UTF-8, line feed endings, one final newline |
| One thing per file where it helps | Code (SQL, Python, Markdown, long expressions) lives in its own file with its natural extension, so editors highlight it and differences are line by line |
| Stable identifiers | Every element keeps its id (step, cell, visual, measure…). Ids make imports update in place and keep comments and lineage attached |
| References by id and name | A reference to another object is `{ id, name }`. On import, the id is used if it exists in the target workspace; otherwise the name; otherwise the import reports an unresolved reference |
| No data, no secrets, no outputs by default | Datasets' rows, credentials, notebook outputs, run results and permissions are not part of a document's files. An explicit option adds data to a workspace archive |
| Unknown keys are kept | A file written by a newer release and imported by an older one of the same major format keeps what it does not understand |
| Defaults are omitted | A key equal to its default is not written, which keeps files short |

## Layout

A document is a folder named `<name>.<kind>`:

```
sales-cleaning.recipe/
  recipe.yaml
  steps/
    s_3aa01z.custom-margin.sql
    s_9bq2ld.score.py

revenue.model/
  model.yaml
  measures/
    m_5t1v9c.margin-forecast.py
  diagram.yaml

q3-overview.dashboard/
  dashboard.yaml
  pages/
    p_1a2b3c.overview.yaml
    p_4d5e6f.details.yaml
  assets/
    logo.png

churn-analysis.notebook/
  notebook.yaml
  cells/
    c_7ha2p0.py
    c_1kk3mz.sql
    c_88dn2q.md

budget.sheet/
  sheet.yaml
  tabs/
    t_1.summary.cells.tsv
    t_1.summary.yaml
    t_2.inputs.cells.tsv
    t_2.inputs.yaml

churn.experiment/
  experiment.yaml
  cells/
    …
```

File names inside a document start with the element id and may carry a readable slug derived from
the element's name; **only the id matters** on import, so renaming an element changes a slug but
never loses history.

## Common header

Every main file (`recipe.yaml`, `model.yaml`, …) starts with:

```yaml
datalab: 1                      # file format major version
kind: recipe
schema_version: 3               # version of this document kind's schema
id: 0193a1f2-7c3e-7b1a-9d2e-5f6a7b8c9d0e
name: Sales cleaning
description: Cleans raw orders and adds margin
tags: [sales]
```

## Recipe

```yaml
datalab: 1
kind: recipe
schema_version: 3
id: 0193a1f2-…
name: Sales cleaning
output:
  dataset: { id: 0193a1f3-…, name: Sales }
  storage: extract                 # or live
  incremental: { key: OrderDate }
parameters:
  - { name: MinDate, type: date, default: 2024-01-01 }
inputs:
  orders: { connection: { id: 0193…, name: ERP }, schema: public, table: orders }
  customers: { dataset: { id: 0193…, name: Customers } }
steps:
  - id: s_8f2k1q
    type: rows.filter
    input: orders
    params:
      condition: { field: Status, op: eq, value: paid }
  - id: s_3aa01z
    type: code.sql
    name: Custom margin
    code: steps/s_3aa01z.custom-margin.sql
  - id: s_c20pxw
    type: combine.join
    params:
      with: customers
      kind: left
      keys: [ { left: CustomerId, right: Id } ]
      columns: [Name, Segment]
```

A graphical step holds only its parameters ([steps.md](steps.md)); its generated code is not
stored, because it is derived. A step whose code the user edited while still matching its type
stores both `params` and a `code:` file reference.

## Data model

```yaml
datalab: 1
kind: model
schema_version: 2
id: 0193…
name: Revenue
datasets:
  - ref: { id: 0193…, name: Sales }
    columns:
      Amount: { format: "#,##0.00 €", default_aggregation: sum }
      InternalCode: { hidden: true }
    calculated_columns:
      - id: k_2m4n6p
        name: Net amount
        expression: "[Amount] * (1 - [Discount])"
  - ref: { id: 0193…, name: Calendar }
    date_table: { column: Date }
relationships:
  - id: r_1q2w3e
    from: { dataset: Sales, columns: [OrderDate] }
    to: { dataset: Calendar, columns: [Date] }
    cardinality: many_to_one
    active: true
measures:
  - id: m_9z8y7x
    name: Total revenue
    folder: Revenue
    format: "#,##0 €"
    expression: SUM(Sales[Net amount])
  - id: m_5t1v9c
    name: Margin forecast
    language: python
    code: measures/m_5t1v9c.margin-forecast.py
hierarchies:
  - id: h_4r5t6y
    name: Calendar
    levels: [Calendar[Year], Calendar[Quarter], Calendar[Month], Calendar[Date]]
```

- Expressions are stored as text in the English form of
  [expression-language.md](expression-language.md); multi-line expressions use a YAML block scalar.
- Diagram positions are in `diagram.yaml`, apart, so moving a box does not show as a change to the
  model (`FR-MODEL-002`).
- Row-level security rules are **not** in the model's files: they are access rules, exported only
  in a workspace archive, in its `security/` folder.

## Dashboard

`dashboard.yaml` holds the data source, theme, dashboard-level filters and the ordered list of
pages; each page is one file:

```yaml
# pages/p_1a2b3c.overview.yaml
id: p_1a2b3c
name: Overview
canvas: { mode: grid, columns: 12, row_height: 64 }
filters:
  - id: f_7u8i9o
    field: { dataset: Sales, column: Region }
    control: list
visuals:
  - id: v_2k9d0a
    kind: chart
    layout: { x: 0, y: 0, w: 6, h: 4 }
    spec:
      spec_version: 1
      type: bar
      variant: stacked
      roles:
        x: [ { field: { dataset: Calendar, column: Month }, grain: month } ]
        y: [ { measure: Total revenue } ]
        series: [ { field: { dataset: Sales, column: Region } } ]
      title: { text: Revenue by month }
```

Visuals are written in a stable order (by id), not by position, so moving a visual changes only
its `layout` lines. The chart `spec` is the [chart specification](chart-spec.md).

## Notebook

```yaml
datalab: 1
kind: notebook
schema_version: 2
id: 0193…
name: Churn analysis
environment: { id: 0193…, name: default }
dataframe_library: pandas
parameters:
  - { name: start, type: date, default: 2026-01-01 }
cells:
  - id: c_4f0a1b
    type: graphical
    step:
      type: data.load
      output: orders
      params: { dataset: { id: 0193…, name: Sales } }
  - id: c_7ha2p0
    type: python
    source: cells/c_7ha2p0.py
  - id: c_1kk3mz
    type: sql
    output: by_region
    source: cells/c_1kk3mz.sql
  - id: c_88dn2q
    type: markdown
    source: cells/c_88dn2q.md
    collapsed: true
```

- The order of `cells` is the order of the notebook.
- Outputs are never exported with a document. A workspace archive made "with outputs" places them
  under `outputs/`, outside the document folder.
- **Jupyter compatibility:** import of `.ipynb` creates Python and Markdown cells; export to
  `.ipynb` is offered separately, with graphical cells written as their generated code. The
  `.ipynb` file is an exchange format, not the stored one, because it mixes outputs with source
  and cannot carry graphical cells.

## Sheet

`sheet.yaml` lists tabs, named ranges, tables, charts (chart specifications with `range` data)
and document settings (regional format, recalculation seed and clock for volatile functions).

Per tab, two files:

**`tabs/t_1.summary.cells.tsv`** — the cell inputs, one filled cell per line, sorted by row then
column, tab-separated:

```
A1	Region
B1	Revenue
A2	West
B2	=SUMIFS(Sales[Amount], Sales[Region], A2)
B5	=SUM(B2:B4)
C2	'=not a formula
```

| Rule | |
|---|---|
| Second field | The input exactly as typed in the stored form: a formula starts with `=`; text that would be read as something else is prefixed with `'`, as in a spreadsheet |
| Escapes | Tab, line feed and backslash inside a value are written `\t`, `\n`, `\\` |
| Types | Numbers, dates (`2026-11-16`), booleans (`TRUE`) are recognised by form; the cell's format is in the YAML file |
| Calculated values | Never written: they are derived |
| Large tabs | The file is split every 100,000 filled cells: `t_1.summary.cells.0001.tsv`, … |

**`tabs/t_1.summary.yaml`** — everything that is not a cell input: column widths and row heights,
formats and styles by range, merged cells, conditional formats, data validation, protection,
frozen panes, dataset views embedded in the tab.

Formats and styles are written **by range**, merged into the largest rectangles, not per cell:

```yaml
formats:
  - { range: "B2:B5", number: "#,##0 €" }
styles:
  - { range: "A1:B1", bold: true, fill: surface-2 }
```

`.xlsx` import and export remain available as an exchange format (`dl-sheet`).

## Experiment

`experiment.yaml` holds the task, target, features, split and training settings of the guided
screen, and the same `cells` structure as a notebook for its pipeline (`FR-ML-002`). Runs, metrics
and models are results, not source: they are not in the files.

## Other objects

| Object | In a workspace archive as |
|---|---|
| Connection | `connections/<name>.yaml` — type, host, database, options; **never credentials** |
| Dataset without recipe (upload, notebook output) | `datasets/<name>.yaml` — columns, types, tags; data only with the "with data" option, as Parquet under `data/` |
| Schedule | `schedules/<name>.yaml` |
| Theme | `themes/<name>.yaml` |
| Registered model | Metadata only; model files with the "with data" option |

## Workspace archive

`POST /workspaces/{id}/export` produces a `.tar.zst` archive:

```
datalab-workspace.yaml          # format version, source deployment version, export date, options
folders.yaml                    # folder tree: ids, names, order
<folder>/<name>.<kind>/…        # one document folder per document, in its workspace folder
connections/  datasets/  schedules/  themes/
security/                       # only when exported by a workspace administrator:
  roles.yaml                    #   members by email or group name, roles, capabilities
  rules.yaml                    #   row-level security rules, sensitive and personal columns
data/                           # only with "with data"
outputs/                        # only with "with outputs"
```

Import (`FR-WS-083`):

1. The archive is unpacked and validated in a sandbox; size and file-count limits apply
   ([application-security.md](../04-security/application-security.md)).
2. A **plan** is shown before anything changes: objects to create, to update (same id), unresolved
   references, connections needing credentials, security rules that name unknown users or groups.
3. The user confirms; the import is one job and one audit event.
4. `security/` is applied only if the importer is a workspace administrator and ticks the option.
   An imported dataset that had rules in the source and has none after import is created private
   to the importer, like derived data (`FR-WS-046`).
5. Imported documents arrive as drafts; nothing is published or refreshed automatically.

## Git

In R1 the format is used by exporting and importing folders or archives, by hand or with the
`datalab` library ([client-python.md](client-python.md)). Synchronising a workspace with a Git
repository automatically is R2 (`FR-VER-006`); the format is designed so that this needs no change:
one object per folder, deterministic content, no volatile field (no "last modified", no version
counters) in the files.

## Versioning and migration

| Number | Changes when | Handling |
|---|---|---|
| `datalab` (format major) | The layout or common rules change incompatibly | Importers support the current and previous major |
| `schema_version` (per kind) | A document kind's structure changes | `dl-doc` migrates older versions on import; exports always write the current one |
| `spec_version`, step `type_version` | A chart or step schema changes | Migrated by their owners |

Each schema change ships with a migration and a fixture of the previous version that must still
import (`NFR-MNT-006`).

## Conformance

- Round trip: document → files → document gives an equal materialised form, for generated
  documents of every kind and for a fixed corpus.
- Determinism: two exports of the same version are byte-identical.
- Stability: a one-element edit in the application changes one file (or one file plus the main
  file when order changes).
- Published JSON Schemas for every YAML file are shipped with the release, so editors can validate
  and complete them.
