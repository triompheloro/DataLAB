# User flows

Each flow names the screens it crosses (`SCR-…`) and the user story it implements (`US-…`).

## First dashboard from a file — US-001

```mermaid
flowchart TD
    A[SCR-SHELL-03 Workspace browser<br/>New ▸ Dataset ▸ Upload file] --> B[SCR-PREP-02 File import<br/>check detected settings and types]
    B -->|Continue| C[SCR-PREP-03 Recipe editor<br/>optional cleaning steps]
    C -->|Publish| D[SCR-PREP-04 Dataset page]
    D -->|Create dashboard| E[SCR-DASH-01 Dashboard editor]
    E --> F[Drag fields to canvas<br/>visuals appear with data]
    F --> G[Add filter control]
    G -->|Publish| H{Shared yet?}
    H -->|No| I[SCR-SHELL-05 Share dialog<br/>pick users or groups]
    H -->|Yes| J[SCR-DASH-02 Viewer]
    I --> J
```

Shortcut: dropping a file anywhere on the workspace browser starts at step B. If the user accepts
all detected settings, "Publish directly" on step B skips the recipe editor.

## Graphical step and code step

State of a single step in a recipe, notebook or machine learning pipeline — US-002, `FR-CODE-005`,
`FR-CODE-006`.

```mermaid
stateDiagram-v2
    [*] --> Graphical: add step from menu
    [*] --> Code: add code step
    Graphical --> Graphical: edit form\n(code regenerated)
    Graphical --> EditedCode: edit code
    EditedCode --> Graphical: save, code matches the pattern\n(form updated from code)
    EditedCode --> ConfirmConvert: save, code does not match
    ConfirmConvert --> Code: user confirms
    ConfirmConvert --> EditedCode: user cancels\n(keeps editing)
    EditedCode --> Graphical: discard code changes
    Code --> Code: edit code
```

The confirmation message reads: "This code can no longer be shown as a form. Keep it as a code
step? You can undo this." with the actions `Keep as code step` and `Continue editing`.

## Step evaluation in a recipe

```mermaid
stateDiagram-v2
    [*] --> Pending
    Pending --> Running: preview requested
    Running --> Ok: result ready
    Running --> Failed: error
    Ok --> Pending: an earlier step changed
    Failed --> Pending: this or an earlier step changed
    Ok --> Disabled: user disables
    Disabled --> Pending: user enables
    note right of Failed: shows the error message\nand a "Fix" link to the form field
```

Later steps after a failed step show "Not evaluated — fix step N first" (`FR-PREP-024`).

## Train a neural network — US-006, US-007

```mermaid
flowchart TD
    A[SCR-PREP-04 Dataset page<br/>Train a model] --> B[SCR-ML-01 Setup: task, target, features]
    B --> C{Data warnings?}
    C -->|Yes| D[Review warnings<br/>exclude or keep columns]
    C -->|No| E
    D --> E[SCR-ML-01 Preprocessing<br/>proposed steps, before/after]
    E --> F[SCR-ML-01 Model<br/>type and hyperparameters, architecture diagram]
    F --> G{Run where?}
    G -->|Background job| H[SCR-ML-03 Run page<br/>live curves]
    G -->|Open as notebook| N[SCR-NB-01 Notebook<br/>same pipeline as graphical cells]
    N -->|Run training cell| H
    H --> I[Run finished: metrics on test split]
    I --> J[SCR-ML-02 Experiment: run table]
    J -->|select runs| K[SCR-ML-04 Compare]
    J -->|change settings| F
    K -->|Register best| L[SCR-ML-05 Registered model]
    L -->|Predict| M[SCR-ML-06 Batch prediction] --> O[SCR-PREP-04 Predictions dataset]
```

## Training job lifecycle

```mermaid
stateDiagram-v2
    [*] --> Queued
    Queued --> Running: resources free
    Queued --> Cancelled: user cancels
    Running --> Succeeded
    Running --> Failed: error or limit exceeded
    Running --> Stopped: user stops\n(best checkpoint kept)
    Running --> Queued: server restart\n(resumes from checkpoint)
    Succeeded --> [*]
    Failed --> [*]
    Stopped --> [*]
    Cancelled --> [*]
```

## Sharing and access to data — US-008

```mermaid
flowchart TD
    A[User opens a document link] --> B{Signed in?}
    B -->|No| C[SCR-SHELL-01 Sign in] --> D
    B -->|Yes| D{Permission on document?}
    D -->|No| E[No-access screen<br/>Request access from owner]
    D -->|Yes| F{Permission on dataset,<br/>or access through documents allowed?}
    F -->|No| G[Document opens; visuals show<br/>'You do not have access to this data']
    F -->|Yes| H{Dataset has row-level security?}
    H -->|No| I[All rows]
    H -->|Yes| J{A rule matches the user?}
    J -->|Yes| K[Only matching rows]
    J -->|No| L[No rows; message explains why]
```

## Simultaneous editing and connection loss — US-009

```mermaid
stateDiagram-v2
    [*] --> Synced
    Synced --> Syncing: local change
    Syncing --> Synced: server acknowledged
    Synced --> Offline: connection lost
    Syncing --> Offline: connection lost
    Offline --> Offline: local change (kept locally)
    Offline --> Merging: connection restored
    Merging --> Synced: changes merged
    note right of Offline: document bar shows\n"Offline — changes kept"\nrunning code is disabled
```

## Scheduled refresh — US-010

```mermaid
flowchart TD
    A[Schedule fires] --> B{Owner active?}
    B -->|No| C[Suspend job, notify administrators]
    B -->|Yes| D[Run recipe into a new extract]
    D --> E{Success?}
    E -->|Yes| F[Swap extract atomically] --> G[Trigger dependents in order]
    E -->|No| H{Retries left?}
    H -->|Yes| I[Wait, retry] --> D
    H -->|No| J[Keep previous extract<br/>notify owner with the error]
```
