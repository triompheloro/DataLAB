# Platform-wide functional requirements

These requirements apply to every module.

## Graphical and code editing — `FR-CODE`

Implements design principle P3.

| ID | Requirement | Release |
|---|---|---|
| FR-CODE-001 | Every graphical step (in a recipe, a notebook or a machine learning pipeline) has a generated code form that the user can display next to its form. | R1 |
| FR-CODE-002 | Generated code is deterministic: the same step configuration always produces the same code. | R1 |
| FR-CODE-003 | Generated code is readable: one operation per statement, column names kept as typed, no internal identifiers. | R1 |
| FR-CODE-004 | Each graphical step type declares its target language: SQL for recipe steps, Python for notebook and machine learning steps. | R1 |
| FR-CODE-005 | The user can edit the generated code of a step. On save, the system parses the code; if it matches the step type's pattern, the form is updated to match the code. | R1 |
| FR-CODE-006 | If edited code no longer matches the pattern of its step type, the step becomes a code step, after the user confirms. The form is replaced by the code editor. | R1 |
| FR-CODE-007 | A code step can be inserted anywhere a graphical step can. | R1 |
| FR-CODE-008 | The user can export a whole recipe or notebook as a single script that runs outside DataLab with documented open-source libraries. | R1 |
| FR-CODE-009 | The code editor provides syntax highlighting, completion of column and dataset names, and inline error display. | R1 |
| FR-CODE-010 | A code step converted from a graphical step can be turned back into a graphical step when its code matches a step pattern again. | R2 |

## Expression language — `FR-EXPR`

| ID | Requirement | Release |
|---|---|---|
| FR-EXPR-001 | DataLab defines one Excel-like expression language used for sheet formulas, calculated columns, measures, filters and row-level security rules. | R1 |
| FR-EXPR-002 | The language is expression-only (no statements), case-insensitive for function names, and uses Excel function names and argument order wherever an Excel equivalent exists. | R1 |
| FR-EXPR-003 | Columns are referenced as `Dataset[Column]`, or `[Column]` inside the dataset that owns the expression. Cells and ranges are referenced as in Excel (`A1`, `A1:B10`, `Sheet2!A1`). | R1 |
| FR-EXPR-004 | The R1 function library covers at least: arithmetic and comparison; logical (`IF`, `IFS`, `AND`, `OR`, `NOT`, `SWITCH`, `IFERROR`); aggregation (`SUM`, `AVERAGE`, `MIN`, `MAX`, `COUNT`, `COUNTA`, `DISTINCTCOUNT`, `MEDIAN`, `STDEV`, `VAR`, `PERCENTILE`); conditional aggregation (`SUMIFS`, `COUNTIFS`, `AVERAGEIFS`); text; date and time; lookup (`XLOOKUP`, `VLOOKUP`, `INDEX`, `MATCH`); math and rounding; type conversion. The exact list is fixed in the API contracts phase and holds at least 150 functions. | R1 |
| FR-EXPR-005 | Measures support filter modification: evaluating an aggregation with added, replaced or removed filters, and comparison with a previous period. | R1 |
| FR-EXPR-006 | An expression over a dataset is translated to a query executed by the analytical engine; it is never evaluated row by row in the browser. | R1 |
| FR-EXPR-007 | The author of a calculated column or a measure can choose its language: Excel-like (default), Python (pandas style, the dataset exposed as a dataframe) or SQL expression. | R1 |
| FR-EXPR-008 | A measure or calculated column gives the same result in a sheet, a dashboard and a notebook, whatever language it is written in. | R1 |
| FR-EXPR-009 | Errors are reported with the position in the expression and a message that names the function or column at fault. | R1 |
| FR-EXPR-010 | The expression editor offers completion, function signatures and documentation, in every supported language. | R1 |
| FR-EXPR-011 | Function names can be displayed and typed in the user's interface language (for example French `SOMME`); expressions are stored in the English form. | R2 |
| FR-EXPR-012 | Python expressions run in the same isolated environment as notebook code (see `NFR-SEC`), never in the application server process. | R1 |

## Simultaneous editing — `FR-COLLAB`

| ID | Requirement | Release |
|---|---|---|
| FR-COLLAB-001 | Several editors can edit the same recipe, data model, sheet, dashboard or notebook at the same time. | R1 |
| FR-COLLAB-002 | A change made by one editor appears for the others within 1 second on a local network, without reload. | R1 |
| FR-COLLAB-003 | Concurrent changes merge automatically without loss. Two changes to the same property resolve to the last one, and both users see the same final state. | R1 |
| FR-COLLAB-004 | Each open document shows who else is present and what each person has selected (cell, visual, step or notebook cell). | R1 |
| FR-COLLAB-005 | Undo and redo apply only to the user's own changes. | R1 |
| FR-COLLAB-006 | If the connection drops, the user can keep editing; changes are merged on reconnection. A visible indicator shows the offline state. | R1 |
| FR-COLLAB-007 | A notebook has one shared kernel per document: all editors see the same outputs and execution state. Each execution records who started it. | R1 |
| FR-COLLAB-008 | Users can attach a comment thread to a cell, visual, step or notebook cell, mention a member, and resolve the thread. | R1 |
| FR-COLLAB-009 | A mentioned user receives an in-application notification. | R1 |
| FR-COLLAB-010 | Viewers see changes to a published document only when the editor publishes it, not while it is being edited. | R1 |

## Versions — `FR-VER`

| ID | Requirement | Release |
|---|---|---|
| FR-VER-001 | Every document keeps a version history, with author and time. Versions are created automatically during editing and when the user names one. | R1 |
| FR-VER-002 | The user can open any version read-only, compare it with the current one, and restore it. Restoring creates a new version. | R1 |
| FR-VER-003 | Dashboards, sheets and recipes have a draft state and a published state. Viewers and dependent documents use the published state. | R1 |
| FR-VER-004 | A deleted document goes to a workspace recycle bin for 30 days (configurable) before permanent deletion. | R1 |
| FR-VER-005 | Documents can be exported to and imported from a documented text file format, suitable for Git. | R1 |
| FR-VER-006 | A workspace can synchronise its documents with a Git repository. | R2 |

## Lineage — `FR-LIN`

| ID | Requirement | Release |
|---|---|---|
| FR-LIN-001 | The system records which sources feed each dataset, and which documents and models use each dataset. | R1 |
| FR-LIN-002 | The user can display the lineage of any object as a graph and navigate to each node they are allowed to see. | R1 |
| FR-LIN-003 | Before deleting or changing the columns of a dataset, the system lists the documents that would break. | R1 |
| FR-LIN-004 | Lineage is available at column level. | R2 |

## Navigation and search — `FR-NAV`

| ID | Requirement | Release |
|---|---|---|
| FR-NAV-001 | A home page lists the user's recent and favourite documents across workspaces. | R1 |
| FR-NAV-002 | Each workspace organises its documents in folders. | R1 |
| FR-NAV-003 | Global search finds objects by name, description, tag and column name, restricted to what the user may see. | R1 |
| FR-NAV-004 | Every object has a name, a description, tags and an owner. | R1 |
| FR-NAV-005 | Every object has a stable link that opens it directly, subject to permission. | R1 |
| FR-NAV-006 | The interface is available in English and French; the user chooses the language and the regional format for numbers and dates. | R1 |
| FR-NAV-007 | The interface offers a light and a dark theme. | R1 |
| FR-NAV-008 | Every action available with the mouse is reachable with the keyboard; frequent actions have shortcuts listed in a help panel. | R1 |
