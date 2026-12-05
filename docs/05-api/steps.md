# Step model

A recipe, a notebook's graphical cells and a machine learning pipeline are all made of **steps**
([ADR-0009](../02-architecture/adr/0009-step-model-and-code-round-trip.md)). One model serves the
form, the generated code and the execution (`FR-CODE-001`…`-007`).

## Step

```json
{
  "id": "s_8f2k1q",
  "type": "rows.filter",
  "type_version": 1,
  "name": "Keep paid orders",
  "enabled": true,
  "inputs": ["s_3aa01z"],
  "output": "paid_orders",
  "params": {
    "condition": { "field": "Status", "op": "eq", "value": "paid" }
  },
  "code": null,
  "note": ""
}
```

| Field | Rule |
|---|---|
| `id` | Chosen by the client when the step is created; unique in the document; `s_` + 6 characters of `[a-z0-9]`; never reused. Comments and lineage anchor on it |
| `type` | An identifier from the catalogue below, or `code.sql` / `code.python` |
| `type_version` | Version of the step type's parameter schema; older versions are migrated on load |
| `name` | Optional; when absent the interface shows the generated effect summary |
| `enabled` | A disabled step passes its first input through unchanged (`FR-PREP-023`) |
| `inputs` | Step ids, or source references (see below). Recipes: when absent, the previous step in order. Notebooks: a dataframe variable name |
| `output` | Recipes: optional name for use as an input of a later step. Notebooks and pipelines: the Python variable the generated code assigns |
| `params` | Validated against the step type's JSON Schema |
| `code` | `null` while the step is graphical: the code shown is generated. Text when the user has edited the code and it still matches the type (kept to preserve their formatting), or always for `code.*` steps |
| `note` | Free text shown under the step |

**Sources** (recipes): `{ "dataset_id": "…" }`, `{ "connection_id": "…", "table": "…", "schema": "…" }`,
`{ "connection_id": "…", "sql": "…" }`, `{ "upload_id": "…", "parse": { … } }`.

## Step type definition

`GET /api/v1/step-types` returns, for each type:

```json
{
  "type": "rows.filter",
  "version": 1,
  "language": "sql",
  "targets": ["recipe", "notebook"],
  "category": "rows",
  "title": { "en": "Filter rows", "fr": "Filtrer les lignes" },
  "params_schema": { "$schema": "https://json-schema.org/draft/2020-12/schema", "…": "…" },
  "form": [
    { "control": "condition_builder", "param": "condition", "columns_from": "input" }
  ],
  "summary": "Keep rows where {condition}",
  "requirements": ["FR-PREP-041"]
}
```

| Part | Purpose |
|---|---|
| `params_schema` | JSON Schema of `params`; the single definition used by the form, the API, the generators and the file format |
| `form` | Declarative description rendered by one generic form component: an ordered list of controls bound to parameters, with visibility conditions. Controls: `column_picker`, `columns_picker`, `condition_builder`, `expression`, `select`, `number`, `text`, `toggle`, `type_picker`, `sort_list`, `aggregation_list`, `join_keys`, `value_map`, `dataset_picker`, `code` |
| `summary` | Template of the one-line effect shown under the step |
| `language`, `targets` | Recipe steps generate SQL; the same type used in a notebook generates Python (`FR-CODE-004`, `FR-NB-022`). A type lists every target it supports |

In the repository a step type is one directory under `steps/` holding the schema, the form, the
generator and matcher for each language, the plan builder (SQL), translations and tests
([repository.md](../02-architecture/repository.md)).

## Generation and matching

```
POST /api/v1/steps/generate   { "type", "type_version", "params", "language", "context" }  →  { "code" }
POST /api/v1/steps/match      { "type", "language", "code", "context" }
                              →  { "match": true,  "params": { … } }
                              |  { "match": false, "reason": "…", "closest_type": "rows.filter" | null }
```

`context` gives the input's columns and types and the names of inputs and output.

| Rule | |
|---|---|
| Deterministic | Same parameters and context → byte-identical code (`FR-CODE-002`) |
| Readable | One operation per statement, the user's column names, no internal identifier (`FR-CODE-003`) |
| Round trip | `match(generate(p)) == p` for every valid `p`; property-tested per type |
| What matches (`FR-CODE-005`) | Code matches a step type when its **canonical form** equals the canonical form of the code generated from the parameters read out of it. Differences that do not change the canonical form are kept: formatting, comments, letter case of keywords, parentheses, reordering of commutative operands, aliases. A changed constant or column changes the parameters read out of the code, so the form follows. Equivalent rewrites outside the generated grammar are refused (for example `BETWEEN` for two comparisons, `NOT (…)`, `USING`, `FILTER`, `COUNT(1)`, `GROUP BY` ordinals, unquoted names), as is any clause or argument the type does not name. A refusal gives `reason` and, when one exists, `closest_type` |
| How matching is verified | Three steps in order: tree pattern matching reads candidate parameters; the parameters are validated (schema and invariants); the code regenerated from them is compared with the edited code by canonical form. For SQL, the engine's own parser must also accept the edited code before the match is returned |
| Parameter invariants | Rules that a JSON Schema cannot state (unique aliases, alternating condition groups, integer against decimal values, pivot values with distinct text forms) are a `validate(params)` function in the step type's directory, called with the schema validation on the form, the API, generation and matching. The schema remains the single definition of structure |
| Edited code | On leaving the code editor: if it matches, `params` are updated and the form follows; if not, the user is asked to confirm conversion to a code step (`FR-CODE-005`, `-006`) |
| Where it runs | In the browser for instant feedback where the generator is available as WebAssembly or TypeScript; the server is the authority and re-validates on publish |

Example, the step above in both targets:

```sql
SELECT *
FROM {input}
WHERE "Status" = 'paid'
```

```python
paid_orders = orders[orders["Status"] == "paid"]
```

Generated Python uses pandas by default (`FR-EXPR-007`'s "pandas style" is the product's
convention); a notebook can set its dataframe library to Polars, in which case every step
generates Polars code. Each step type must provide both.

## Code steps

| Type | Contract |
|---|---|
| `code.sql` | One `SELECT` statement. `{input}` (or `{name}` for a named input) refers to inputs. Goes through the user SQL guard |
| `code.python` (recipe) | Body of `def transform(df, params):` returning a dataframe. The query service hands the secured result of the previous steps to a task sandbox as a file and takes the returned dataframe back as a file; the sandbox has no data access of its own. Marks the recipe as not fully pushable |
| `code.python` (notebook) | An ordinary Python cell |

## Catalogue of step types (R1)

Identifiers are stable. The parameter schemas of the recipe and notebook transformations, except
`privacy.pseudonymise` (see the backlog's "Deviations"), are in [step-parameters.md](step-parameters.md); the notebook-only and machine learning types get theirs
with their work packages. This table fixes the list, names and coverage.

### Recipe and notebook transformations

| Type | Does | Requirement |
|---|---|---|
| `columns.select` | Keep the listed columns, in order | `FR-PREP-040` |
| `columns.remove` | Remove columns | `FR-PREP-040` |
| `columns.rename` | Rename one or several columns | `FR-PREP-040` |
| `columns.reorder` | Change column order | `FR-PREP-040` |
| `columns.duplicate` | Copy a column | `FR-PREP-040` |
| `columns.change_type` | Convert types, with format and error handling | `FR-PREP-040` |
| `columns.split` | Split by delimiter or position, into columns or rows | `FR-PREP-040` |
| `columns.merge` | Concatenate columns with a separator | `FR-PREP-040` |
| `rows.filter` | Keep rows matching a condition | `FR-PREP-041` |
| `rows.sort` | Sort by columns | `FR-PREP-041` |
| `rows.keep_top`, `rows.remove_top` | First or last N rows | `FR-PREP-041` |
| `rows.remove_duplicates` | On all or chosen columns, keeping first or last | `FR-PREP-041` |
| `rows.remove_empty` | Rows empty in all or chosen columns | `FR-PREP-041` |
| `rows.sample` | Random or systematic sample, with seed | `FR-PREP-041` |
| `values.replace` | Replace values, exact or by pattern | `FR-PREP-042` |
| `values.fill` | Fill down, up, with a constant or a statistic | `FR-PREP-042` |
| `values.trim` | Trim and collapse white space | `FR-PREP-042` |
| `values.change_case` | Upper, lower, proper | `FR-PREP-042` |
| `values.extract` | Extract by pattern, position or delimiter | `FR-PREP-042` |
| `values.round` | Round, floor, ceiling | `FR-PREP-042` |
| `values.clip` | Limit to a range | `FR-PREP-042` |
| `add.expression` | New column from an expression | `FR-PREP-043` |
| `add.conditional` | New column from a list of conditions and results | `FR-PREP-043` |
| `add.index` | Row number, optionally per group | `FR-PREP-043` |
| `add.date_part` | Year, quarter, month, week, day, weekday, hour | `FR-PREP-043` |
| `combine.join` | Join with another input: kind, keys, columns to bring | `FR-PREP-044` |
| `combine.append` | Union of inputs, matching columns by name | `FR-PREP-044` |
| `reshape.group` | Group and aggregate | `FR-PREP-045` |
| `reshape.pivot` | Rows to columns | `FR-PREP-045` |
| `reshape.unpivot` | Columns to rows | `FR-PREP-045` |
| `reshape.transpose` | Swap rows and columns | `FR-PREP-045` |
| `dates.parse` | Text to date with a format | `FR-PREP-046` |
| `dates.convert_zone` | Time-zone conversion | `FR-PREP-046` |
| `dates.difference` | Difference between two dates in a unit | `FR-PREP-046` |
| `text.length` | Length of text | `FR-PREP-046` |
| `quality.assert` | Rule with action: stop or flag | `FR-PREP-048` |
| `privacy.pseudonymise` | Hash with a salt, mask or generalise | [privacy.md](../04-security/privacy.md) |
| `code.sql`, `code.python` | Code step | `FR-PREP-047` |

### Notebook-only cells

| Type | Does | Requirement |
|---|---|---|
| `data.load` | Load a dataset, a connection table or an upload into a dataframe | `FR-NB-021` |
| `data.save` | Save a dataframe as a dataset | `FR-NB-027` |
| `viz.chart` | Chart from a dataframe; parameters are a [chart specification](chart-spec.md) | `FR-NB-023` |
| `stats.describe` | Summary per column | `FR-NB-024` |
| `stats.correlation` | Correlation matrix | `FR-NB-024` |
| `stats.distribution` | Distribution of a column, optionally by group | `FR-NB-024` |
| `stats.missing` | Missing-value map | `FR-NB-024` |
| `stats.compare_groups` | Group comparison | `FR-NB-024` |
| `stats.test` | t-test, chi-square, ANOVA, normality, correlation significance | `FR-NB-025` |

### Machine learning pipeline

All generate Python; preprocessing steps are fitted on the training split and saved in the
pipeline.

| Type | Does | Requirement |
|---|---|---|
| `ml.split` | Train, validation, test or K-fold | `FR-ML-010` |
| `ml.impute` | Missing values | `FR-ML-011` |
| `ml.outliers` | Detect and treat outliers | `FR-ML-012` |
| `ml.encode` | Categorical encoding | `FR-ML-013` |
| `ml.scale` | Scaling and transforms | `FR-ML-014` |
| `ml.numeric_features` | Binning, polynomial, interactions | `FR-ML-015` |
| `ml.date_features` | Date-derived features | `FR-ML-016` |
| `ml.text_features` | Counts, bag-of-words, TF-IDF | `FR-ML-017` |
| `ml.aggregate_features` | Group statistics, lags, rolling windows | `FR-ML-018` |
| `ml.select_features` | Feature selection | `FR-ML-019` |
| `ml.reduce` | Principal component analysis | `FR-ML-020` |
| `ml.balance` | Class weights, resampling | `FR-ML-021` |
| `ml.custom_transformer` | Code step with the fit/transform interface | `FR-ML-022` |
| `ml.model.<family>` | One per model family of `FR-ML-030`: `linear`, `logistic`, `tree`, `random_forest`, `gradient_boosting`, `knn`, `svm`, `naive_bayes`, `kmeans`, `dbscan`, `hierarchical` | `FR-ML-030` |
| `ml.model.neural_network` | Layers, activations, dropout, normalisation, embeddings | `FR-ML-031` |
| `ml.train` | Loss, optimiser, schedule, batch size, epochs, early stopping, seed, resources | `FR-ML-032` |
| `ml.search` | Grid or random search over parameter ranges | `FR-ML-036` |
| `ml.evaluate` | Metrics and diagnostic charts on the test split, with optional breakdown by a column | `FR-ML-064`…`-067`, `-069` |
| `ml.explain` | Feature importance, partial dependence, contributions for one prediction | `FR-ML-068` |
| `ml.register` | Register the trained model with its pipeline and schemas | `FR-ML-047`, `-080`, `-082` |
| `ml.predict` | Apply a registered model to a dataframe | `FR-ML-083` |

A step type marked R2 in the requirements (for example `FR-PREP-049`) is not in this list.

## Plan building (recipes)

Each SQL-target step type also provides `params → relational plan node`. The recipe's plan is the
composition of its steps' nodes; the SQL shown to the user is generated from the same parameters
and is the faithful display of that plan
([query-engine.md](../02-architecture/query-engine.md)). A test per step type asserts that
executing the generated SQL and executing the plan node give the same rows.

## Adding a step type

One directory in `steps/`, its translations and tests, nothing else (`NFR-MNT-007`). The work
package template of the backlog phase carries the checklist: schema, form, generators and matchers
for each target, plan builder, summary, round-trip property test, equivalence test between SQL and
Python results on the same input, documentation.
