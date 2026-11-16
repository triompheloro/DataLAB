# Actors and use cases

## Actors

| Actor | Persona | Description |
|---|---|---|
| Viewer | Marc | Opens and interacts with documents shared with them. Cannot change them. |
| Editor | Amina, Lin | Creates and edits connections, datasets, models, sheets, dashboards, notebooks and experiments. |
| Workspace administrator | Sofia | Manages members, permissions, security rules and schedules of a workspace. |
| Platform administrator | Sofia or Jonas | Manages users, single sign-on, global settings and the audit log. |
| Scheduler | System | Runs refreshes, notebooks and training jobs at planned times. |
| Identity provider | External system | Authenticates users through OpenID Connect. |
| Data source | External system | Database or file that DataLab reads. |

Roles are cumulative: an editor can do everything a viewer can; a workspace administrator can do
everything an editor can.

## Overview

```mermaid
flowchart LR
    viewer([Viewer])
    editor([Editor])
    wsadmin([Workspace administrator])
    padmin([Platform administrator])
    sched([Scheduler])
    idp([Identity provider])
    src([Data source])

    subgraph DataLab
        uc1(Sign in)
        uc2(View and filter a dashboard)
        uc3(Explore data in a sheet)
        uc4(Export a document)
        uc5(Connect to a source)
        uc6(Prepare a dataset with a recipe)
        uc7(Define a data model)
        uc8(Build a dashboard)
        uc9(Analyse in a notebook)
        uc10(Train and register a model)
        uc11(Run batch prediction)
        uc12(Edit a document together)
        uc13(Manage members and permissions)
        uc14(Define row-level security)
        uc15(Schedule a refresh or a run)
        uc16(Manage users and single sign-on)
        uc17(Consult the audit log)
    end

    viewer --- uc1 & uc2 & uc3 & uc4
    editor --- uc5 & uc6 & uc7 & uc8 & uc9 & uc10 & uc11 & uc12
    wsadmin --- uc13 & uc14 & uc15
    padmin --- uc16 & uc17
    sched --- uc15
    uc1 --- idp
    uc5 --- src
    uc6 --- src
```

## Main flow: from source to shared dashboard

```mermaid
flowchart LR
    A[Create connection] --> B[Build recipe<br/>graphical and code steps]
    B --> C[Publish dataset]
    C --> D[Add to data model<br/>relationships and measures]
    D --> E[Build dashboard]
    D --> F[Open in sheet]
    C --> G[Use in notebook]
    E --> H[Share with workspace<br/>row-level security applies]
    C --> I[Schedule refresh]
```

## Main flow: from dataset to predictions

```mermaid
flowchart LR
    A[Governed dataset] --> B[Preprocess and<br/>engineer features]
    B --> C[Split train / validation / test]
    C --> D[Configure model<br/>form or code]
    D --> E[Training job<br/>background, GPU if present]
    E --> F[Run recorded in experiment]
    F --> G{Compare runs}
    G -->|not good enough| D
    G -->|best run| H[Register model version]
    H --> I[Batch prediction]
    I --> J[Predictions dataset]
    J --> K[Dashboard or sheet]
```

## Use-case to requirement map

| Use case | Requirements |
|---|---|
| Sign in | `FR-WS-001`…`FR-WS-008` |
| Connect to a source | `FR-PREP-001`…`FR-PREP-012` |
| Prepare a dataset with a recipe | `FR-PREP-020`…`FR-PREP-062`, `FR-CODE` |
| Define a data model | `FR-MODEL`, `FR-EXPR` |
| Explore data in a sheet | `FR-SHEET` |
| Build, view and filter a dashboard | `FR-DASH` |
| Analyse in a notebook | `FR-NB` |
| Train and register a model, run batch prediction | `FR-ML` |
| Edit a document together | `FR-COLLAB`, `FR-VER` |
| Manage members, permissions, row-level security | `FR-WS-020`…`FR-WS-045` |
| Schedule a refresh or a run | `FR-WS-060`…`FR-WS-066` |
| Consult the audit log | `FR-WS-050`…`FR-WS-055` |
