# Notebooks — `FR-NB`

A notebook is an ordered list of cells run by a kernel. The distinguishing requirement is that any
common operation can be done through a graphical cell that generates editable Python, while code
cells stay first-class.

## Cells

| ID | Requirement | Release |
|---|---|---|
| FR-NB-001 | Cell types: Python code, SQL, text (Markdown with formulas), and graphical cell. | R1 |
| FR-NB-002 | Cells can be added, deleted, moved, duplicated, split, merged, collapsed and converted between code types. | R1 |
| FR-NB-003 | A cell can be run alone, with all cells above, with all cells below, or the whole notebook. Execution can be interrupted. | R1 |
| FR-NB-004 | Each cell shows its execution state (never run, queued, running, done, failed, stale), duration, and who ran it. | R1 |
| FR-NB-005 | A cell is marked stale when a cell it depends on has been edited or re-run since its own last execution. | R1 |
| FR-NB-006 | Outputs supported: text, tables (paged over all rows), static and interactive charts, images, HTML (sanitised), errors with traceback. | R1 |
| FR-NB-007 | A dataframe output is shown in a grid with sorting, filtering and column profiles, without loading all rows in the browser. | R1 |
| FR-NB-008 | A SQL cell queries datasets and dataframes by name, and stores its result in a named dataframe usable by later cells. | R1 |
| FR-NB-009 | Outputs are saved with the notebook and shown on opening without re-execution. | R1 |
| FR-NB-010 | A variable panel lists the kernel's variables with type, shape and a preview. | R1 |
| FR-NB-011 | Code cells have completion, signature help, documentation on hover, and linting. | R1 |
| FR-NB-012 | Text cells are edited in a rich text editor; the Markdown source stays accessible. | R1 |
| FR-NB-013 | R and Julia kernels. | R2 |

## Graphical cells

| ID | Requirement | Release |
|---|---|---|
| FR-NB-020 | A graphical cell has a form, an input dataframe chosen from the kernel's variables or the workspace's datasets, a named output, and generated Python code (`FR-CODE-001`). | R1 |
| FR-NB-021 | Graphical cell: **load data** from a dataset, a connection table or an uploaded file. | R1 |
| FR-NB-022 | Graphical cells for every transformation of `FR-PREP-040` to `FR-PREP-046`, generating Python. | R1 |
| FR-NB-023 | Graphical cell: **chart**, with the same visual types and field roles as dashboards (`FR-DASH-020`). | R1 |
| FR-NB-024 | Graphical cell: **descriptive statistics** — summary per column, correlation matrix, distribution, missing-value map, group comparison. | R1 |
| FR-NB-025 | Graphical cell: **statistical test** — t-test, chi-square, ANOVA, normality, correlation significance, with a plain-language reading of the result. | R1 |
| FR-NB-026 | Graphical cells for every machine learning step of `FR-ML-010` to `FR-ML-046`. | R1 |
| FR-NB-027 | Graphical cell: **save** a dataframe as a dataset in the workspace. | R1 |
| FR-NB-028 | The user switches a graphical cell between form view, code view and both side by side. Editing the code follows `FR-CODE-005` and `FR-CODE-006`. | R1 |
| FR-NB-029 | A graphical cell's form validates its input against the actual columns of the input dataframe and reports missing columns before running. | R1 |
| FR-NB-030 | A menu on a dataframe output proposes the graphical cells applicable to it (filter, chart, statistics…), inserting the new cell below. | R1 |
| FR-NB-031 | Users can define their own graphical cell types from a parametrised code template, shared in the workspace. | R2 |

## Kernel and environment

| ID | Requirement | Release |
|---|---|---|
| FR-NB-040 | Each notebook runs in its own isolated kernel with CPU, memory and time limits set by the workspace administrator (`NFR-SEC-020`). | R1 |
| FR-NB-041 | The default Python environment includes pandas, Polars, NumPy, SciPy, scikit-learn, statsmodels, PyTorch, Matplotlib, Plotly and the DataLab client library. Exact versions are fixed in the architecture phase. | R1 |
| FR-NB-042 | A platform administrator can define additional environments (list of packages) that editors choose per notebook. Packages come from a repository configured by the administrator, which may be an internal mirror. | R1 |
| FR-NB-043 | Kernel code accesses datasets only through the DataLab client library, which applies the permissions and row-level security of the user who runs the code. | R1 |
| FR-NB-044 | Kernel code has no network access by default; a platform administrator can allow listed destinations. | R1 |
| FR-NB-045 | Connection credentials are never exposed to kernel code; a connection is used by name through the client library. | R1 |
| FR-NB-046 | Editors can store secrets (API keys) in the workspace; kernel code reads them by name and their values are masked in outputs. | R1 |
| FR-NB-047 | The user can restart the kernel, and restart then run all. An idle kernel is stopped after a configurable delay; its outputs remain. | R1 |
| FR-NB-048 | The interface shows the kernel's memory and CPU use, and GPU use when one is attached. | R1 |
| FR-NB-049 | A notebook can request a GPU when the server has one and the workspace is allowed to use it. | R1 |

## Use and exchange

| ID | Requirement | Release |
|---|---|---|
| FR-NB-060 | Import and export Jupyter `.ipynb` files. On export, graphical cells become code cells holding their generated code. | R1 |
| FR-NB-061 | Export a notebook to HTML, PDF and a Python script (`FR-CODE-008`). | R1 |
| FR-NB-062 | A notebook can declare parameters, set at run time by the user or by a schedule. | R1 |
| FR-NB-063 | A notebook can be scheduled (`FR-WS-060`); each scheduled run keeps its own executed copy with outputs. | R1 |
| FR-NB-064 | A notebook can be published as a read-only report that hides code and shows text and outputs, for viewers. | R1 |
| FR-NB-065 | A published notebook report can expose its parameters as input controls so that viewers re-run it with their values. | R2 |
