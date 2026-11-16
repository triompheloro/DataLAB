# Sheets — `FR-SHEET`

A sheet document contains one or more tabs. Each tab is one of two kinds:

- **Free grid:** cells hold values and formulas, as in Excel. Limited in size (`FR-SHEET-003`).
- **Dataset view:** a grid bound to a dataset, with no row limit, where operations apply to whole
  columns and are executed by the analytical engine.

## Grid

| ID | Requirement | Release |
|---|---|---|
| FR-SHEET-001 | A sheet document holds several tabs that can be added, renamed, reordered, duplicated, coloured, hidden and deleted. | R1 |
| FR-SHEET-002 | The grid supports cell selection (single, range, multiple ranges, whole row or column), keyboard navigation and editing equivalent to Excel's main shortcuts. | R1 |
| FR-SHEET-003 | A free grid tab supports at least 1,000,000 rows by 1,000 columns of addressable space and at least 5,000,000 filled cells. | R1 |
| FR-SHEET-004 | Scrolling stays fluid whatever the size, by loading only the visible rows. | R1 |
| FR-SHEET-005 | Copy, cut and paste work inside DataLab and with Excel and other applications, preserving values and, inside DataLab, formulas and formats. | R1 |
| FR-SHEET-006 | Fill handle: dragging extends values, series and formulas with relative references. | R1 |
| FR-SHEET-007 | Rows and columns can be inserted, deleted, resized, hidden, grouped and frozen. | R1 |
| FR-SHEET-008 | Undo and redo cover every grid action (`FR-COLLAB-005`). | R1 |
| FR-SHEET-009 | Find and replace over a selection, a tab or the document, with match-case and whole-cell options. | R1 |

## Formulas

| ID | Requirement | Release |
|---|---|---|
| FR-SHEET-020 | A cell beginning with `=` holds a formula in the expression language (`FR-EXPR`). A formula bar shows and edits the active cell's formula. | R1 |
| FR-SHEET-021 | References are relative, absolute or mixed (`A1`, `$A$1`, `A$1`), and can point to other tabs. | R1 |
| FR-SHEET-022 | A formula can reference dataset columns and model measures (`=SUM(Sales[Amount])`, `=[Total revenue]`). | R1 |
| FR-SHEET-023 | A formula that returns several values spills into neighbouring cells; a blocked spill is reported as an error. | R1 |
| FR-SHEET-024 | Recalculation is automatic and incremental: only cells depending on a change are recomputed. | R1 |
| FR-SHEET-025 | Circular references are detected and reported in the cells involved. | R1 |
| FR-SHEET-026 | Error values follow Excel's (`#DIV/0!`, `#N/A`, `#NAME?`, `#REF!`, `#VALUE!`, `#NUM!`, `#SPILL!`), each with an explanation on hover. | R1 |
| FR-SHEET-027 | Named ranges can be defined and used in formulas. | R1 |
| FR-SHEET-028 | The user can trace the precedents and dependents of a cell. | R1 |

## Formatting and data tools

| ID | Requirement | Release |
|---|---|---|
| FR-SHEET-040 | Cell formats: number, currency, percentage, date, time, text, custom format codes compatible with Excel's. | R1 |
| FR-SHEET-041 | Cell styles: font, size, bold, italic, underline, colours, borders, alignment, wrap, merge. | R1 |
| FR-SHEET-042 | Conditional formatting by rule, colour scale, data bar and icon set. | R1 |
| FR-SHEET-043 | A range can be declared a table with header, filter buttons, sorting, total row and structured references. | R1 |
| FR-SHEET-044 | Data validation: list, range, type, custom formula, with a drop-down for lists. | R1 |
| FR-SHEET-045 | Charts can be inserted in a tab, using the same visual types as dashboards (`FR-DASH-020`). | R1 |
| FR-SHEET-046 | Cells can be locked and a tab protected against editing. | R1 |

## Dataset views and pivot tables

| ID | Requirement | Release |
|---|---|---|
| FR-SHEET-060 | A dataset view tab shows a dataset in the grid with sorting, filtering, column hiding and reordering, on the full data whatever its size. | R1 |
| FR-SHEET-061 | A calculated column can be added in a dataset view; it is computed for all rows by the engine. | R1 |
| FR-SHEET-062 | A status bar shows count, sum, average, minimum and maximum of the selection, computed on the full data for a dataset view. | R1 |
| FR-SHEET-063 | A pivot table is built by dragging fields to rows, columns, values and filters, from a dataset or a data model. | R1 |
| FR-SHEET-064 | Pivot values use measures or aggregations (sum, count, distinct count, average, minimum, maximum, median), with display as percentage of row, column or grand total. | R1 |
| FR-SHEET-065 | Pivot tables support subtotals, grand totals, expanding and collapsing levels, sorting by value, and drill-through to the underlying rows. | R1 |
| FR-SHEET-066 | Pivot tables and dataset views update when the dataset is refreshed. | R1 |
| FR-SHEET-067 | A dataset view's sorting, filtering and column operations can be saved as a recipe (`FR-PREP-020`). | R1 |
| FR-SHEET-068 | Editing values directly in a dataset view, recorded as correction steps. | R2 |

## Import and export

| ID | Requirement | Release |
|---|---|---|
| FR-SHEET-080 | Import an `.xlsx` file as a sheet document, keeping values, formulas, formats, tables and named ranges. Unsupported features are listed in an import report. | R1 |
| FR-SHEET-081 | Export a sheet document to `.xlsx` (formulas preserved where an Excel equivalent exists), CSV (one tab) and PDF. | R1 |
| FR-SHEET-082 | Printing with page setup: orientation, margins, scaling, print area, repeated header rows. | R1 |
| FR-SHEET-083 | Excel macros (VBA) are not executed; importing a file that contains them reports it. | R1 |
