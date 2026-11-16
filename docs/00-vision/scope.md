# Scope

This document sets the boundary of the first release (MVP) and what is deferred. The detailed split
per requirement is made in `docs/01-requirements`; this page is the high-level contract.

## In scope for the first release

One thin, end-to-end slice per module.

| Module | First release includes |
|---|---|
| Connect & Prepare | Upload CSV, Excel and Parquet files; connect to PostgreSQL, MySQL and SQL Server; graphical steps (filter, sort, rename, change type, remove or add columns, join, append, group, pivot and unpivot, fill and replace values); custom SQL or Python step; step list with preview; scheduled refresh |
| Data Model | Relationships between tables; calculated columns; measures in one expression language; model diagram view |
| Sheets | Grid over a dataset or free cells; core formula set; sorting, filtering, formatting; pivot tables; export to Excel and CSV |
| Dashboards | Drag-and-drop canvas; core chart types (bar, line, area, pie, scatter, table, pivot table, single value); filters and cross-filtering; share inside a workspace; export to PDF and image |
| Notebooks | Python and SQL cells; graphical cells for the same operations as Connect & Prepare and Machine Learning, plus chart and descriptive statistics, each showing editable generated code; read and write governed datasets; isolated execution |
| Machine Learning | Tabular data only. Preprocessing and feature engineering as graphical steps with editable code (missing-value imputation, encoding of categories, scaling, binning, date and text-length features, outlier handling, feature selection, train/validation/test split); training of classical models (regression, classification, clustering) and of neural networks (fully connected networks configured by form: layers, activation, optimiser, epochs, early stopping), or any model in hand-written Python; training runs as background jobs with live loss and metric curves, on a GPU when the server has one; experiment tracking (parameters, metrics, code version, dataset version) and run comparison; model registry with versions; batch prediction written back as a dataset |
| Workspace & Administration | Local accounts and single sign-on (OIDC); workspaces; roles (administrator, editor, viewer); object permissions; row-level security; audit log; encrypted connection credentials |
| Collaboration | Simultaneous editing of every document type by several users, presence indicators, comments, version history |
| Platform | Single-command install with Docker Compose; offline operation; backup and restore procedure; English and French interface |

## Deferred to later releases

- Additional connectors (cloud warehouses, REST APIs, NoSQL, streaming).
- Maps and custom chart plug-ins.
- Machine learning on images, free text, audio and time series (convolutional, recurrent and
  transformer networks through the graphical interface). Hand-written code can already do this in
  a notebook.
- Automatic hyperparameter search and automated model selection.
- Real-time model serving through an API endpoint.
- Feature store shared across projects.
- Distributed training and distributed data processing across several machines.
- R and other notebook languages.
- Natural-language questions and AI assistance.
- Embedding dashboards in external sites; public links.
- Email subscriptions and data alerts.
- Kubernetes Helm chart and high-availability deployment.
- Native mobile applications (dashboards are responsive in the browser).
- Marketplace for extensions.

## Out of scope

- A hosted cloud service operated by the project.
- A data warehouse or storage engine of its own for very large data; DataLab queries sources and
  keeps extracts, it does not replace a warehouse.
- Data entry applications and forms.
- Compatibility with Power BI (`.pbix`) or Tableau (`.twbx`) file formats.
- Excel macro (VBA) execution.

## Decisions taken in the requirements phase

| Topic | Decision | Requirement |
|---|---|---|
| Expression language | Excel-like by default; Python (pandas style) or SQL selectable per measure or calculated column | `FR-EXPR` |
| Sheets formula set | At least 150 functions, list fixed in the API contracts phase | `FR-EXPR-004` |
| Graphical neural network training | Tabular data only in the first release | `FR-ML-031`, `FR-ML-038` |
| Data volume | Interactive response on 100 million rows per dataset on the reference server (16 cores, 64 GB) | `NFR-PERF` |
| Collaboration | Simultaneous editing in the first release | `FR-COLLAB` |
