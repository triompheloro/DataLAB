# Step parameters of the recipe step types

The parameter schemas that [steps.md](steps.md) deferred to the work packages. Each type's
`params_schema` is the JSON Schema form of its table below; the checks marked **invariant** are not
expressible in JSON Schema and live in the type's `validate(params)` function
([steps.md](steps.md), "Generation and matching"). All types have `type_version` 1. Every type
listed here targets `recipe` and `notebook`, and generates SQL for recipes and Python for
notebooks; the Python form changes no parameter.

## Shared definitions

| Name | Definition |
|---|---|
| `Column` | A column name of the step's input, as a string. Must exist in the input's columns when the step is evaluated; otherwise the step fails with an error naming the column (`FR-PREP-024`) |
| `Columns` | A non-empty array of distinct `Column` (**invariant**: distinct) |
| `Type` | One of `text`, `integer`, `decimal`, `boolean`, `date`, `timestamp`, `duration`, `binary` (`FR-PREP-060`); `decimal` may carry `precision` (1 to 38) and `scale` |
| `Condition` | The filter tree of [data-queries.md](data-queries.md) ("Filter"), where a leaf `field` is the name of a column of the step's input as a string (`"field": "Status"`), or a leaf is `{ "expression": "…" }` in the expression language (row context). An empty tree is not allowed |
| `Value` | A literal of the column's type, or `{ "parameter": "Name" }` referring to a recipe parameter ([file-format.md](file-format.md), "Recipe"). Wherever a step parameter or a condition operand takes a value, it takes a `Value`; in an `Expression` a recipe parameter is written by its bare name, as in [expression-language.md](expression-language.md) ("References") |
| `Expression` | Text in the [expression language](expression-language.md), row context. The step is invalid when it does not parse or type-check against the input's columns (`FR-EXPR-009`) |
| `Sort` | Array of `{ "column": Column, "direction": "asc" \| "desc" (default "asc"), "nulls": "first" \| "last" (default "last") }`, non-empty |
| `Aggregation` | `{ "function": "sum" \| "average" \| "min" \| "max" \| "count" \| "count_distinct" \| "median" \| "first" \| "last", "column": Column (absent for `count` of rows), "alias": text }`; the function must suit the column's type (**invariant**) |
| `Alias` | A new column name: non-empty text, at most 128 characters, **invariant**: unique among the step's output columns |
| `Group` | Optional `by`: `Columns`, absent for a whole-input aggregate |

## Columns (`FR-PREP-040`)

| Type | Parameters |
|---|---|
| `columns.select` | `columns`: `Columns`, in output order |
| `columns.remove` | `columns`: `Columns`; **invariant**: not every column of the input |
| `columns.rename` | `renames`: non-empty array of `{ "from": Column, "to": Alias }`; **invariant**: `from` distinct, final names unique |
| `columns.reorder` | `columns`: `Columns` listing the columns to move first, in order; the others keep their order after them |
| `columns.duplicate` | `column`: `Column`; `alias`: `Alias` (default: the column name followed by ` copy`) |
| `columns.change_type` | `changes`: non-empty array of `{ "column": Column, "type": Type, "format": text (optional; date and timestamp patterns, or a decimal separator for text to decimal), "on_error": "fail" \| "empty" (default "empty") }`; **invariant**: one change per column |
| `columns.split` | `column`: `Column`; `mode`: `"delimiter"` \| `"position"`; `delimiter`: text (mode delimiter); `positions`: array of increasing integers (mode position); `into`: `"columns"` \| `"rows"` (default "columns"); `max_parts`: integer ≥ 2 (optional); `aliases`: array of `Alias` (optional; default the column name followed by `_1`, `_2`…); `keep_source`: boolean (default false) |
| `columns.merge` | `columns`: `Columns` with at least two; `separator`: text (default empty); `alias`: `Alias`; `skip_empty`: boolean (default true); `keep_sources`: boolean (default false) |

## Rows (`FR-PREP-041`)

| Type | Parameters |
|---|---|
| `rows.filter` | `condition`: `Condition` |
| `rows.sort` | `sort`: `Sort` |
| `rows.keep_top`, `rows.remove_top` | `count`: integer ≥ 1; `from`: `"first"` \| `"last"` (default "first"); `sort`: `Sort` (optional; required when `from` is `"last"`, **invariant**, because the order of an unsorted input is not defined) |
| `rows.remove_duplicates` | `columns`: `Columns` (optional; absent means all columns); `keep`: `"first"` \| `"last"` (default "first"); `sort`: `Sort` (**invariant**: required when `columns` is present, to define which row is first) |
| `rows.remove_empty` | `columns`: `Columns` (optional; absent means all columns); `when`: `"all_empty"` \| `"any_empty"` (default "all_empty") |
| `rows.sample` | `method`: `"random"` \| `"systematic"`; `size`: `{ "rows": integer ≥ 1 }` or `{ "percent": number > 0 and ≤ 100 }`; `seed`: integer (required for `random`, **invariant**; a sample is reproducible, `FR-CODE-002`) |

## Values (`FR-PREP-042`)

| Type | Parameters |
|---|---|
| `values.replace` | `columns`: `Columns`; `mappings`: non-empty array of `{ "from": value or text, "to": value or null, "match": "exact" \| "contains" \| "pattern" (default "exact"), "case_sensitive": boolean (default false) }`; the pattern syntax is the regular expressions of the expression language's `REGEXREPLACE` |
| `values.fill` | `columns`: `Columns`; `direction`: `"down"` \| `"up"` \| `"constant"` \| `"statistic"`; `value`: any value (direction constant); `statistic`: `"mean"` \| `"median"` \| `"min"` \| `"max"` \| `"mode"` (direction statistic; numeric columns for all but `mode`, **invariant**); `order`: `Sort` (required for `down` and `up`, **invariant**); `partition`: `Columns` (optional) |
| `values.trim` | `columns`: `Columns` (text columns); `collapse`: boolean (default true; collapse inner white space) |
| `values.change_case` | `columns`: `Columns` (text columns); `case`: `"upper"` \| `"lower"` \| `"proper"` |
| `values.extract` | `column`: `Column`; `mode`: `"pattern"` \| `"position"` \| `"before"` \| `"after"` \| `"between"`; `pattern`: text; `start`, `length`: integers (position); `delimiter`, `end_delimiter`: text; `occurrence`: integer ≥ 1 (default 1); `alias`: `Alias` (optional; absent replaces the column's values) |
| `values.round` | `columns`: `Columns` (numeric columns); `mode`: `"round"` \| `"floor"` \| `"ceiling"`; `digits`: integer from -15 to 15 (default 0). `round` follows the rule of [expression-language.md](expression-language.md), "Decided behaviours" |
| `values.clip` | `columns`: `Columns` (numeric or date columns); `min`, `max`: values of the column's type, at least one present; **invariant**: `min` ≤ `max` |

## New column (`FR-PREP-043`)

| Type | Parameters |
|---|---|
| `add.expression` | `alias`: `Alias`; `expression`: `Expression` |
| `add.conditional` | `alias`: `Alias`; `cases`: non-empty array of `{ "when": Condition, "then": value or Expression }`; `otherwise`: value, `Expression` or null (default null); **invariant**: the `then` values and `otherwise` have one type (the rule for `IF`, [expression-language.md](expression-language.md)) |
| `add.index` | `alias`: `Alias`; `start`: integer (default 1); `order`: `Sort` (required, **invariant**, so the numbering is deterministic); `partition`: `Columns` (optional) |
| `add.date_part` | `column`: `Column` (date or timestamp); `part`: `"year"` \| `"quarter"` \| `"month"` \| `"week"` \| `"day"` \| `"weekday"` \| `"hour"`; `alias`: `Alias`; `week_starts_on`: `"monday"` \| `"sunday"` (part week and weekday; default "monday") |

## Combine (`FR-PREP-044`)

| Type | Parameters |
|---|---|
| `combine.join` | `with`: the second input (the name of one of the recipe's inputs, or a step id); `kind`: `"inner"` \| `"left"` \| `"right"` \| `"full"` \| `"semi"` \| `"anti"`; `keys`: non-empty array of `{ "left": Column, "right": Column }` (types must be comparable, **invariant**); `columns`: `Columns` of the second input to bring, or `"all"` (default `"all"`; ignored for `semi` and `anti`, which bring none); `prefix`: text applied to the brought columns whose names clash with the first input (default `right_`). A join never matches rows whose key is empty, on either side, although empty equals empty in comparisons: an empty key is no key, as in SQL joins (unmatched rows stay for `left`, `right`, `full` and `anti`) |
| `combine.append` | `others`: non-empty array of inputs (names of the recipe's inputs, or step ids); `match`: `"by_name"` (the only value in R1; columns are matched by name, case-insensitively); `missing`: `"fill_empty"` \| `"fail"` (default "fill_empty") for columns absent from an input; `origin`: `Alias` (optional; a column naming the input of each row) |

## Reshape (`FR-PREP-045`)

| Type | Parameters |
|---|---|
| `reshape.group` | `by`: `Columns` (optional; absent aggregates the whole input); `aggregations`: non-empty array of `Aggregation` (**invariant**: aliases unique and not equal to a `by` column) |
| `reshape.pivot` | `by`: `Columns` (rows kept); `column`: `Column` (the column whose values become columns); `values`: array of distinct text forms, non-empty (the explicit list of pivot values, **invariant**: distinct text forms; a pivot never discovers its columns at run time, so the output schema is known); `aggregations`: non-empty array of `Aggregation`; `name_pattern`: text with `{value}` and `{alias}` placeholders (default `{value}` for one aggregation, `{value}_{alias}` otherwise) |
| `reshape.unpivot` | `columns`: `Columns` (the columns turned into rows); `name_column`: `Alias` (default `Attribute`); `value_column`: `Alias` (default `Value`); `skip_empty`: boolean (default false); **invariant**: the columns have one type or a type they all convert to |
| `reshape.transpose` | `header_column`: `Column` (optional; the column whose values name the output columns; absent names them `Column 1`…); `name_column`: `Alias` (default `Attribute`); **invariant**: the transposed columns share one type, otherwise they are converted to text; the step is not pushed down |

## Text and dates (`FR-PREP-046`)

| Type | Parameters |
|---|---|
| `dates.parse` | `column`: `Column` (text); `format`: text (a date and time pattern with `yyyy`, `MM`, `dd`, `HH`, `mm`, `ss`, `SSS` and the literal characters); `type`: `"date"` \| `"timestamp"` (default "date"); `zone`: IANA zone name (timestamp; default "UTC"); `alias`: `Alias` (optional; absent replaces the column); `on_error`: `"fail"` \| `"empty"` (default "empty") |
| `dates.convert_zone` | `column`: `Column` (timestamp); `from_zone`, `to_zone`: IANA zone names; `alias`: `Alias` (optional) |
| `dates.difference` | `start`, `end`: `Column` (date or timestamp); `unit`: `"years"` \| `"months"` \| `"days"` \| `"hours"` \| `"minutes"` \| `"seconds"`; `alias`: `Alias`; months and years are complete units (the `DATEDIF` rule of [expression-language.md](expression-language.md)) |
| `text.length` | `column`: `Column` (text); `alias`: `Alias` |

## Quality (`FR-PREP-048`)

| Type | Parameters |
|---|---|
| `quality.assert` | `rule`: one of `{ "kind": "not_empty", "columns": Columns }`, `{ "kind": "unique", "columns": Columns }`, `{ "kind": "in_range", "column": Column, "min": value, "max": value }` (at least one bound), `{ "kind": "in_list", "column": Column, "values": non-empty array }`, `{ "kind": "matches", "column": Column, "pattern": text }`; `on_failure`: `"stop"` \| `"flag"`; `flag_column`: `Alias` (when `on_failure` is `"flag"`, **invariant**: required then and absent otherwise; a boolean column, true on rows that break the rule); `message`: text (optional). With `stop`, a failing rule fails the step and the refresh with the number of rows that break it |

## Code steps

`code.sql` and `code.python` have the contract of [steps.md](steps.md), "Code steps". They have no
parameters of their own: the code is the step, and the inputs are the step's top-level `inputs`
(their names are those usable as `{name}`). `transform(df, params)` of a Python recipe step
receives the first input as `df` and the recipe parameters as `params`; several inputs are not
supported in R1.

## Versions

A change that alters the meaning of an existing parameter increments `type_version` and adds a
migration from the previous version, applied when a recipe is loaded (`steps.md`, "Step").
