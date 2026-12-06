# Step types

A step type is one directory under `steps/sql/` (recipe steps) or `steps/python/` (notebook and
pipeline steps), named after the type with `.` written `_` (`rows.filter` is `rows_filter`). The
loader (`datalab_query.planner.steptypes.load`) finds it, checks it against this contract and lists
it in `GET /api/v1/step-types`; adding a directory is the only change needed (`NFR-MNT-007`). A
directory that does not honour the contract is not listed and is logged with the reason.

```
steps/sql/rows_filter/
  __init__.py            defines STEP, a StepType
  translations/en.json   {"title": "...", "summary": "... {condition} ..."}
  translations/fr.json   the same keys
  tests/                 round trip, equivalence, plan tests (WP-M2-24 and the type work packages)
```

## `STEP`

| Field | Rule |
|---|---|
| `type` | `area.name` in lower case, as in steps.md |
| `version` | Whole number from 1; each increase has `migrations[n]`, a function from the parameters of version `n` to those of `n + 1`, for every `n` before the current version |
| `language` | `sql` or `python`: the language of the code the type generates |
| `targets` | Subset of `recipe`, `notebook`, `pipeline`; `recipe` types live in `steps/sql`, the others in `steps/python` |
| `category` | Group in the interface |
| `params_schema` | JSON Schema (draft 2020-12) of an object; the single definition of structure |
| `form` | Controls of steps.md, each bound to a property of the schema (the `code` control of a code step is bound to `code`) |
| `requirements` | Requirement identifiers the type serves |
| `validate(params)` | Invariants the schema cannot state, as a list of `Problem(path, code)`; `path` is a pointer from the step (`/params/columns`), `code` a code that has a message in both languages under `fields.` of `services/common/datalab_common/messages` |
| `plan(params, inputs, context)` | The plan node over the plans of the inputs, from parameters only: no data, file or connection. `context` (`PlanContext`) gives the code of a code step, the names and columns of the inputs and the recipe's parameters |
| `generators`, `matchers` | Per target, filled by WP-M2-24 and the type work packages |
| `takes_code` | The step carries its text in `code` (code steps); it is then required |

Translations hold the only visible text: `title` and `summary`, whose `{name}` placeholders name
parameters of the schema. Both languages have the same keys.

## Validation

`require_valid(registry, step, path)` migrates a step to the current version and refuses it with
the field named (`/steps/3/params/columns/0`): the shape of the step, its type and version, the
schema, then `validate`. Generate, preview and publish call it. A disabled step is checked for its
shape and type only: its parameters do not run.

## Plan composition

`datalab_query.planner.recipe.compose` chains the plans of the enabled steps by `inputs` (absent:
the previous step); a disabled step passes its first input through. The number of steps (200) and
the size of the plan, written out (20,000 nodes), are bounded. A step whose plan is a
`Materialise` node (`code.python`) cuts the plan: see `planner/materialise.py`.
