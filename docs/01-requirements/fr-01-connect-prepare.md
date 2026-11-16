# Connect & Prepare — `FR-PREP`

## Connections

| ID | Requirement | Release |
|---|---|---|
| FR-PREP-001 | An editor can upload CSV, TSV, Excel (`.xlsx`, `.xls`), Parquet and JSON (line-delimited or array of objects) files, up to a size limit set by the platform administrator (default 5 GB). | R1 |
| FR-PREP-002 | For delimited files, the system detects encoding, delimiter, quote character, header row and column types, and lets the user override each. | R1 |
| FR-PREP-003 | For Excel files, the user chooses the sheet, named table or cell range to import. | R1 |
| FR-PREP-004 | An editor can create a connection to PostgreSQL, MySQL/MariaDB and Microsoft SQL Server. | R1 |
| FR-PREP-005 | A connection is tested before it is saved; failure shows the driver's error message. | R1 |
| FR-PREP-006 | Connection credentials are stored encrypted, are never returned to the browser after saving, and never appear in logs or exports. | R1 |
| FR-PREP-007 | The user can browse a connection's schemas, tables, views and columns, and preview the first rows of a table. | R1 |
| FR-PREP-008 | A connection supports TLS, with a custom certificate authority where needed. | R1 |
| FR-PREP-009 | Use of a connection is controlled by permission, separately from the datasets built on it. | R1 |
| FR-PREP-010 | A file can be replaced by a new upload with the same structure without rebuilding the recipe. | R1 |
| FR-PREP-011 | Connectors are plug-ins with a documented interface, so a new source can be added without changing the core. | R1 |
| FR-PREP-012 | Additional connectors: SQLite, Oracle, ODBC, S3-compatible object storage, SFTP, REST API, BigQuery, Snowflake, ClickHouse, MongoDB. | R2 |

## Recipes

| ID | Requirement | Release |
|---|---|---|
| FR-PREP-020 | A recipe is an ordered list of steps starting from one or more inputs: connection tables, files or other datasets. | R1 |
| FR-PREP-021 | The recipe editor shows the step list, the configuration of the selected step, and a data preview of the result after that step. | R1 |
| FR-PREP-022 | The preview is computed on a sample (default: first 10,000 rows; alternatives: random sample, full data) and states which is in use. | R1 |
| FR-PREP-023 | The user can insert, edit, reorder, disable, duplicate, rename and delete steps. | R1 |
| FR-PREP-024 | A step that fails is marked with its error; later steps are marked as not evaluated; earlier steps stay usable. | R1 |
| FR-PREP-025 | Each column header in the preview shows its type and a profile: count of distinct, empty and invalid values, distribution chart, minimum and maximum. | R1 |
| FR-PREP-026 | Acting on the preview (column menu, cell selection, header drag) creates the corresponding step. | R1 |
| FR-PREP-027 | For SQL sources, steps are pushed down to the source database where possible; the user can see the query sent. | R1 |
| FR-PREP-028 | A recipe can take parameters (text, number, date, list) usable in its steps. | R1 |
| FR-PREP-029 | A recipe can be displayed as a flow graph when it has several inputs. | R1 |
| FR-PREP-030 | The system suggests cleaning steps from the column profile (trim spaces, fix type, remove duplicates). | R2 |

## Graphical step types

Each type has a form and generates SQL (`FR-CODE-004`).

| ID | Step types | Release |
|---|---|---|
| FR-PREP-040 | **Columns:** select, remove, rename, reorder, duplicate, change type, split by delimiter or position, merge. | R1 |
| FR-PREP-041 | **Rows:** filter by condition, sort, keep or remove top/bottom rows, remove duplicates, remove empty rows, sample. | R1 |
| FR-PREP-042 | **Values:** replace, fill down or up, fill empty with constant or statistic, trim, change case, extract by pattern, round, clip. | R1 |
| FR-PREP-043 | **New column:** from expression (`FR-EXPR`), conditional column, index, date part, from examples (R2). | R1 |
| FR-PREP-044 | **Combine:** join (inner, left, right, full, semi, anti; one or several keys), append (union) with column matching by name. | R1 |
| FR-PREP-045 | **Reshape:** group and aggregate, pivot, unpivot, transpose. | R1 |
| FR-PREP-046 | **Text and dates:** parse dates with a format, time-zone conversion, date difference, text length. | R1 |
| FR-PREP-047 | **Code step:** SQL over the previous step's result, or Python receiving and returning a dataframe. | R1 |
| FR-PREP-048 | **Quality:** assert a rule (not empty, unique, in range, in list, matches pattern); on failure, either stop the refresh or flag rows. | R1 |
| FR-PREP-049 | **Fuzzy:** fuzzy join and clustering of similar text values. | R2 |

## Datasets and refresh

| ID | Requirement | Release |
|---|---|---|
| FR-PREP-060 | Publishing a recipe produces a dataset with a name, description, column descriptions and column types (text, integer, decimal, boolean, date, timestamp, duration, binary; list and struct in R2). | R1 |
| FR-PREP-061 | A dataset is stored as an extract, or left live (queried at the source on each use) when the source is a database. The editor chooses per dataset. | R1 |
| FR-PREP-062 | A refresh can be started manually, on a schedule (`FR-WS-060`), or through the API. | R1 |
| FR-PREP-063 | A refresh is atomic: readers see the previous extract until the new one is complete; a failed refresh leaves the previous extract in place. | R1 |
| FR-PREP-064 | Each refresh records start, duration, row count, status and error, viewable as a history. | R1 |
| FR-PREP-065 | Incremental refresh: only rows newer than a chosen date or key column are loaded. | R1 |
| FR-PREP-066 | Refreshing a dataset triggers the refresh of datasets that depend on it, in dependency order. | R1 |
| FR-PREP-067 | The system keeps the previous extract versions for a configurable period, and a machine learning run can pin the version it used. | R1 |
| FR-PREP-068 | A column can be tagged as sensitive; sensitive columns are masked for users without the dedicated permission. | R1 |
| FR-PREP-069 | A dataset can be exported to CSV, Excel and Parquet, subject to the export permission. | R1 |
| FR-PREP-070 | A dataset can be written back to a database table through a connection. | R2 |
