# Competitive analysis

This document positions DataLab against the tools it aims to replace or combine. It records what to
keep from each and what gap DataLab fills. Statements about other products describe their general,
well-known characteristics; verify details against vendor documentation before quoting them
externally.

## Capability overview

| Tool | Licence | Prepare | Data model | Spreadsheet | Dashboards | Notebooks | Self-hosted sharing |
|---|---|---|---|---|---|---|---|
| Power BI (Desktop + Service) | Proprietary | Yes (Power Query) | Yes (DAX) | No | Yes | No | Paid server edition only |
| Tableau (Desktop, Prep, Server) | Proprietary | Yes (Prep) | Partial | No | Yes | No | Yes (paid) |
| Excel | Proprietary | Yes (Power Query) | Yes (Power Pivot) | Yes | Basic | No | No |
| Jupyter + pandas | Open source (BSD) | Code only | No | No | No | Yes | Yes (JupyterHub) |
| Metabase | Open source (AGPL) + paid edition | Limited | Partial | No | Yes | No | Yes |
| Apache Superset | Open source (Apache-2.0) | No | Partial (datasets, metrics) | No | Yes | No | Yes |
| Databricks | Proprietary platform built on open-source components (Spark, MLflow) | Code, in notebooks | Partial | No | Basic | Yes | No (vendor cloud) |
| **DataLab (target)** | Open source (AGPL) | Yes | Yes | Yes | Yes | Yes | Yes |

Machine learning is a separate axis: among the tools above, only Jupyter (through Python libraries)
and Databricks (training jobs, experiment tracking, model registry, serving) cover it. DataLab
targets the Databricks workflow on a single self-hosted server, with a graphical path alongside code.

## What to learn from each

| Tool | Keep | Avoid |
|---|---|---|
| Power BI | Applied-steps list in Power Query; relationships view; measures reused across visuals; cross-filtering between visuals | Separate authoring and sharing products; desktop app limited to Windows; two languages (M and DAX) to learn |
| Tableau | Drag fields onto shelves to build a chart; "show me" chart suggestions; visual quality | Weak data preparation inside the main tool; cost |
| Excel | Immediate grid editing; formula bar; pivot tables; universal familiarity | Logic hidden in cells; no lineage; row limits; file copies |
| Jupyter | Cell-based exploration; full Python ecosystem; open file format | Hidden execution state; hard for non-coders; no built-in governance |
| Databricks | One place from raw data to trained model; experiment tracking with run comparison; model registry; notebooks tied to governed data | Cloud-only and costly; code-first, closed to non-coders; cluster management exposed to users |
| Metabase | Question builder that non-experts understand; quick install | Limited modelling and preparation |
| Superset | SQL lab; wide database support; scalable architecture | Steep setup and learning curve for business users |

## The gap DataLab fills

No existing open-source tool covers preparation, modelling, spreadsheet, dashboards, notebooks and
machine learning with one dataset and one permission model. Organisations assemble several tools and connect them
with exports. DataLab's position follows from the four design principles in
[product-vision.md](product-vision.md):

1. **Sovereign:** everything, including sharing and scheduling, runs on the organisation's servers.
2. **Integrated:** one dataset and one measure definition across all modules.
3. **Reversible graphical and code editing:** unlike BI tools (graphical only) and notebooks (code
   only), each graphical step shows editable code.
4. **Approachable:** the grid and the step list make it usable by someone who knows Excel.

## Risks of this position

| Risk | Mitigation |
|---|---|
| Scope: seven modules is the work of several products | Thin end-to-end slice per module in the first release; strict out-of-scope list in [scope.md](scope.md) |
| Being worse than each specialist tool | Compete on integration, not on feature count per module |
| Reversible code editing is technically hard | Limit round-tripping to a defined set of operations; everything else is a custom code step |
| Running user code is a security risk | Isolated execution with resource limits, specified in the security phase |
