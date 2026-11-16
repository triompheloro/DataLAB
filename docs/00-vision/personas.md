# Personas

Five personas use DataLab. When their needs conflict, the **data analyst** has priority.

## Summary

| Persona | Role in DataLab | Main modules | Writes code? |
|---|---|---|---|
| Amina, data analyst (**primary**) | Builds datasets, models and dashboards for others | All | Some SQL, little Python |
| Marc, business user | Views and filters dashboards, does simple analysis | Dashboards, Sheets | No |
| Lin, data scientist | Explores data, builds statistical and machine learning models | Notebooks, Machine Learning, Connect & Prepare | Python and SQL daily |
| Sofia, workspace administrator | Manages users, permissions, connections and schedules | Administration | No |
| Jonas, platform operator | Installs, upgrades, backs up and monitors the deployment | Outside the application | Shell and configuration |

## Amina — data analyst (primary)

- **Background:** five years of Excel and Power BI, comfortable with pivot tables, writes simple SQL.
- **Goals:** turn raw exports and database tables into reliable dashboards; reuse the same cleaned
  data and definitions across reports.
- **Frustrations today:** rewriting the same logic in Power Query, DAX and Excel; not knowing which
  file is the current one; depending on a data engineer for every new source.
- **Needs from DataLab:** graphical preparation with visible steps; measures defined once; fast
  preview on large tables; clear errors when a source changes.
- **Typical task:** connect a sales database and a targets spreadsheet, join them, define
  "revenue vs target", build a dashboard, share it with the sales team with each region seeing only
  its own rows.

## Marc — business user

- **Background:** sales manager, uses Excel daily, has never written a query.
- **Goals:** answer his own questions quickly; trust the numbers.
- **Frustrations today:** waiting days for a changed report; dashboards he cannot adjust.
- **Needs from DataLab:** filters and drill-down that are obvious; export to Excel and PDF; a grid
  that behaves like the spreadsheet he knows.
- **Typical task:** open the sales dashboard, filter to his region and quarter, open the underlying
  data in a sheet, add a pivot table.

## Lin — data scientist

- **Background:** Python, pandas and scikit-learn daily; works in Jupyter.
- **Goals:** explore quickly, build models, hand results to analysts.
- **Frustrations today:** governed data is locked inside the BI tool; notebooks are hard to share
  with non-coders.
- **Needs from DataLab:** real Python with her usual libraries; direct access to governed datasets;
  the ability to publish a result as a dataset others can use; no graphical layer in her way.
- **Needs for machine learning:** training that keeps running when she closes the browser; a GPU
  when available; every run recorded so she can compare and reproduce them.
- **Typical task:** load a governed dataset in a notebook, impute, encode and scale features, train
  a neural network as a background job, compare runs, register the best model and write predictions
  back as a new dataset that Amina adds to a dashboard.

## Sofia — workspace administrator

- **Background:** team lead or IT contact, not a developer.
- **Goals:** give the right people the right access; keep credentials safe; know who did what.
- **Needs from DataLab:** roles and groups mapped from the company directory; row-level security
  rules she can read; an audit log she can search; scheduled refresh with failure alerts.

## Jonas — platform operator

- **Background:** system administrator, runs Docker and Kubernetes services.
- **Goals:** a deployment that is boring to run.
- **Needs from DataLab:** one-command install; documented backup and restore; upgrades without data
  loss; health checks, logs and metrics in standard formats; no outbound network requirement.

## Design consequences

- Every common task must be possible without code (Marc, Amina), yet code must never be hidden or
  blocked (Lin). This is principle P3.
- Lin's notebook must not be slowed down by the graphical layer: a code cell is a first-class cell.
- Permissions must be understandable by a non-developer (Sofia).
