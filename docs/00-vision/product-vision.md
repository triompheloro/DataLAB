# Product vision

## Problem

A data team today typically uses four separate tools:

- a spreadsheet (Excel) for quick, ad hoc work;
- a preparation tool (Power Query, scripts) to clean and reshape data;
- a business intelligence tool (Power BI, Tableau) to build and share dashboards;
- notebooks (Jupyter with pandas) for statistics and machine learning, often on yet another
  platform (Databricks or similar) for training and tracking models.

Each tool has its own data copy, its own formula or query language, its own permission system and
its own licence. Moving work between them means exporting files, rewriting logic and losing track of
where a number came from. The leading BI tools are proprietary, and their sharing features depend on
the vendor's cloud, which many organisations cannot use for sensitive data.

## Vision

DataLab is a single open-source web application, hosted by the organisation that uses it, in which a
dataset can be connected, cleaned, modelled, explored in a grid, visualised in a dashboard and
analysed in a notebook, with one permission model and one lineage from source to chart.

## Target users

Teams and organisations that need shared, governed analytics on their own infrastructure. The
primary persona is the data analyst. See [personas.md](personas.md).

## Design principles

These principles settle design conflicts. They are listed in priority order: when two conflict, the
higher one wins.

| # | Principle | What it means in practice |
|---|---|---|
| P1 | **Secure and sovereign by default** | Self-hosted. No data, telemetry or request leaves the deployment unless an administrator enables it. Works with no internet access. Every access is authorised and audited. User code runs isolated. |
| P2 | **One platform, one dataset** | A dataset prepared once is usable in the spreadsheet, the dashboards and the notebooks without export or copy. Measures are defined once in the data model and give the same result everywhere. |
| P3 | **Every click is code, every code is editable** | Each graphical action produces readable SQL or Python that the user can view and edit. Edited code is shown back in the graphical interface when it can be represented, and kept as a custom code step when it cannot. |
| P4 | **As approachable as a spreadsheet** | A business user who knows Excel completes common tasks without training and without writing code. Advanced features stay out of the way until needed. |

P4 is last in the order only for conflict resolution. It still applies to every screen: a feature
that only works for experts is incomplete.

## Product modules

| Module | Purpose | Comparable to |
|---|---|---|
| Connect & Prepare | Connect to files and databases; clean and reshape data as a recorded list of steps | Power Query, Tableau Prep |
| Data Model | Relationships between tables, calculated columns, reusable measures | Power BI model and DAX measures |
| Sheets | Spreadsheet grid with formulas and pivot tables over datasets | Excel |
| Dashboards | Drag-and-drop charts, filters, interactive reports, sharing | Power BI reports, Tableau |
| Notebooks | Cells that are either graphical operations or hand-written code, with statistics and machine learning | Jupyter, pandas, scikit-learn |
| Machine Learning | The full data science workflow: preprocessing and feature engineering, training of classical models and neural networks, experiment tracking, model registry, batch prediction | Databricks (machine learning part), MLflow |
| Workspace & Administration | Workspaces, users, roles, permissions, schedules, audit log | Power BI Service, Tableau Server |

## Success criteria for the first release

1. An analyst can go from a CSV file or a SQL database to a shared interactive dashboard without
   leaving DataLab and without writing code.
2. The same dataset and the same measure are usable from a sheet, a dashboard and a notebook, and
   return identical values.
3. Every graphical preparation or notebook step exposes its generated code, and that code can be
   edited by hand.
4. A data scientist can go from a governed dataset to a trained neural network and a dataset of
   predictions inside DataLab: preprocessing, feature engineering, training, comparison of runs and
   batch prediction, through graphical steps or hand-written code.
5. A viewer only ever sees the rows and objects their role allows, and every access appears in the
   audit log.
6. The whole platform installs on one machine with a single documented command and runs offline.

## Licence

AGPL-3.0-or-later. Consequences for implementation:

- Dependencies must have an AGPL-compatible licence (for example MIT, BSD, Apache-2.0, LGPL, GPL-3.0).
- Dependencies under GPL-2.0-only, SSPL, "source-available" or proprietary licences are not allowed.
- The licence of every new dependency is checked automatically in continuous integration.
