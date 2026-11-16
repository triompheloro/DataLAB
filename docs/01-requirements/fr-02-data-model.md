# Data Model — `FR-MODEL`

A data model groups datasets, their relationships, calculated columns and measures, so that sheets,
dashboards and notebooks share the same definitions.

| ID | Requirement | Release |
|---|---|---|
| FR-MODEL-001 | An editor can create a data model in a workspace and add datasets to it. A dataset can belong to several models. | R1 |
| FR-MODEL-002 | The model is shown as a diagram: one box per dataset listing its columns, one line per relationship. Boxes can be moved, and positions are saved. | R1 |
| FR-MODEL-003 | A relationship links one or several columns of two datasets and has a cardinality: one-to-one, one-to-many or many-to-one. | R1 |
| FR-MODEL-004 | A relationship is created by dragging a column onto another or through a form. The system checks the declared cardinality against the data and warns if it does not hold. | R1 |
| FR-MODEL-005 | The system proposes relationships from matching column names and types; the editor accepts or rejects each. | R1 |
| FR-MODEL-006 | When a visual, pivot table or query uses columns from several datasets, the system joins them along the relationships without the user writing a join. | R1 |
| FR-MODEL-007 | If two datasets are connected by more than one path, the system refuses the ambiguous model and asks the editor to mark one relationship as inactive. | R1 |
| FR-MODEL-008 | Filters propagate from the "one" side of a relationship to the "many" side. | R1 |
| FR-MODEL-009 | Many-to-many relationships and filter propagation in both directions. | R2 |
| FR-MODEL-010 | An editor can add a calculated column to a dataset in the model, written in any language of `FR-EXPR-007`. | R1 |
| FR-MODEL-011 | An editor can define a measure with a name, expression, description, display format and folder. | R1 |
| FR-MODEL-012 | A measure can reference other measures. Circular references are rejected with a message naming the cycle. | R1 |
| FR-MODEL-013 | The measure editor shows a live result of the measure for a chosen breakdown, to check it while writing. | R1 |
| FR-MODEL-014 | Each column has a display name, description, default format, default aggregation, and can be hidden from report authors. | R1 |
| FR-MODEL-015 | A column can be given a semantic type (country, region, city, latitude, longitude, currency, percentage, URL, image URL) used by visuals. | R1 |
| FR-MODEL-016 | An editor can define a hierarchy (for example year, quarter, month, day) used for drill-down. | R1 |
| FR-MODEL-017 | The model has a designated date table, created automatically on request, which enables period comparisons in measures (`FR-EXPR-005`). | R1 |
| FR-MODEL-018 | Row-level security rules (`FR-WS-040`) are defined on the model's datasets and apply to every document that uses the model. | R1 |
| FR-MODEL-019 | Renaming a column or a measure updates every expression and document that references it. | R1 |
| FR-MODEL-020 | Deleting a column or a measure in use is blocked until the editor has seen the list of affected documents (`FR-LIN-003`). | R1 |
| FR-MODEL-021 | A model has a draft and a published state; documents use the published state (`FR-VER-003`). | R1 |
| FR-MODEL-022 | A model can be queried by external tools through a documented API that returns measures broken down by columns. | R1 |
| FR-MODEL-023 | Aggregation tables: the system answers a query from a pre-aggregated dataset when one fits. | R2 |
