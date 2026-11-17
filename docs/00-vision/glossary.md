# Glossary

These terms have one meaning throughout the specification, the interface and the code. Use the term
in the first column and no synonym (demonstration only, not to be merged).

| Term | Definition |
|---|---|
| Workspace | A container for a team's connections, datasets, sheets, dashboards and notebooks, with its own members and permissions |
| Connection | Saved access to a data source (server address and encrypted credentials). Contains no data |
| Source | The external system or file that data comes from |
| Dataset | A named table produced by a recipe, usable by every module. The unit of sharing and permission for data |
| Recipe | The ordered list of steps that turns one or more sources into a dataset |
| Step | One transformation in a recipe or notebook. Either a graphical step or a code step |
| Graphical step | A step configured through a form; it generates code that the user can view and edit |
| Code step | A step written by hand in SQL or Python that has no graphical form |
| Extract | A copy of a dataset's data stored by DataLab for fast querying |
| Refresh | Re-running a recipe to update an extract |
| Data model | A set of datasets with relationships, calculated columns and measures |
| Relationship | A declared link between columns of two datasets, used to combine them automatically |
| Measure | A named, reusable aggregation defined in the data model (for example total revenue) |
| Calculated column | A column defined by an expression evaluated for each row |
| Expression | A formula in the Excel-like expression language, or its Python or SQL alternative, that computes a value |
| Sheet | A spreadsheet document made of tabs; each tab is a free grid or a dataset view |
| Dataset view | A sheet tab bound to a dataset, where operations apply to whole columns on the full data |
| Environment | A named set of Python packages available to a kernel or training job |
| Sandbox | The isolated, resource-limited container in which user code runs |
| Pivot table | A cross-tabulation of a dataset by rows, columns and aggregated values |
| Dashboard | A document made of pages that arrange visuals and filters |
| Visual | One chart, table or value on a dashboard page |
| Cross-filtering | Selecting a mark in one visual filters the other visuals on the page |
| Notebook | A document made of ordered cells executed by a kernel |
| Cell | One unit of a notebook: graphical cell, code cell (Python or SQL) or text cell |
| Kernel | The isolated process that executes a notebook's code |
| Feature | A column used as input to a model |
| Feature engineering | Steps that create or transform features (encoding, scaling, derived columns) |
| Pipeline | The ordered preprocessing and feature engineering steps saved with a model, re-applied identically at prediction time |
| Experiment | A named group of runs that address the same modelling problem |
| Run | One training execution, recorded with its parameters, metrics, code version and dataset version |
| Training job | A run executed in the background on the server, outside the notebook kernel |
| Model | The trained result of a run, stored with its pipeline |
| Model registry | The versioned catalogue of models approved for use |
| Batch prediction | Applying a registered model to a dataset to produce a new dataset of predictions |
| Role | A named set of permissions: administrator, editor or viewer |
| Row-level security | A rule that restricts which rows of a dataset a user or group can see |
| Audit log | The append-only record of who did what and when |
| Lineage | The traceable chain from a source through recipes and datasets to the documents that use them |
| Work package | A unit of implementation work given to a development agent, with requirements and acceptance criteria |
