# Screens — Notebooks and Machine Learning (`SCR-NB`, `SCR-ML`)

## SCR-NB-01 — Notebook editor

**Purpose:** analyse with graphical cells and code in one document. **Covers:** `FR-NB-001`…`-049`,
`FR-COLLAB-007`. Uses the editor frame.

```
+--------------------------------------------------------------------------------+
| ← | Churn analysis ✎ | Saved                 (AM)(LW) | 💬 | ⟲ | Share | ▶ Run all |
+--------------------------------------------------------------------------------+
| + Cell ▾ | ▶ ▶▶ ■ ⟳ | Python 3 · default env ▾ | ● Idle · 2.1/8 GB · GPU — | ⋯  |
+-------------+-------------------------------------------------+----------------+
| OUTLINE     | [1] ⛁ Load data                  ✓ 1.2 s · AM   | VARIABLES      |
| 1 Load data |     Dataset [ customers ▾ ] → df                | df     DataFrame|
| 2 Fill empty|     ▸ df · 50,000 × 12                 [Form|Split|Code]|  50000 × 12   |
| 3 Chart     |-------------------------------------------------| X_train ndarray|
| 4 # Notes   | [2] ✎ Fill empty                 ✓ 0.3 s · AM   |   40000 × 31   |
| 5 Code      |  Form                 |  Code                   | model  MLP     |
| 6 Train     |  Input  [ df      ▾]  |  df = df.assign(        |----------------|
|             |  Column [ age     ▾]  |    age=df["age"].fillna(| DATA           |
| DATA        |  With   [ Median  ▾]  |      df["age"].median())| ▤ customers    |
| ▤ customers |  Output [ df       ]  |  )                      | ▤ sales        |
| ▤ sales     |     ▸ df · 50,000 × 12                 [Form|Split|Code]|                |
|             |-------------------------------------------------|                |
|             | [3] </> Python                   ⚠ stale · LW   |                |
|             |  features = df.drop(columns=["churned"])        |                |
|             |-------------------------------------------------|                |
|             |              + Code   + SQL   + Text   + Graphical ▾             |
+-------------+-------------------------------------------------+----------------+
| Kernel idle · last run by Lin 14:02                                            |
+--------------------------------------------------------------------------------+
```

**Toolbar:** add cell; run cell, run all below, interrupt, restart; environment picker
(`FR-NB-042`); kernel status with memory, CPU and GPU (`FR-NB-048`); `⋯`: Parameters, Schedule,
Publish as report, Import/Export (ipynb, HTML, PDF, script), Clear outputs.

**Cells**
- Header: execution count, type icon and name (graphical cells), state, duration, who ran it
  (`FR-NB-004`). States: never run (grey), queued, running (spinner and elapsed time), done ✓,
  failed ⚠, stale (amber "stale" label — `FR-NB-005`).
- A cell has a left gutter: run button on hover, drag handle, comment marker. Cell menu: move,
  duplicate, convert, split, collapse input or output, delete.
- Between cells, a thin insert bar appears on hover: `+ Code`, `+ SQL`, `+ Text`, `+ Graphical ▾`.
  The graphical menu is grouped: Data, Transform, Chart, Statistics, Machine learning, Save.
- Shortcuts follow Jupyter (Shift+Enter run and advance, A/B insert above/below, and so on).
- Other users' cursors and selected cells show in their presence colour.

**Outputs**
- Dataframes render as a collapsed summary line (`▸ df · rows × columns`); expanding shows the data
  grid with column profiles (`FR-NB-007`). The output menu proposes applicable graphical cells:
  "Filter…", "Chart…", "Describe…", "Train a model…" (`FR-NB-030`).
- Errors show the message first and the traceback collapsed, with "Go to line".
- Long outputs are height-limited with "Show all".

**Left panel:** `Outline` (cells by name or first heading; click scrolls; drag reorders) and `Data`
(workspace datasets; drag one into the notebook to create a "Load data" cell).

**Right panel:** `Variables` (`FR-NB-010`; click previews; dataframes offer "Open as cell output").

**States**
- New notebook: one empty code cell and a row of starting points: "Load a dataset", "Upload a
  file", "Write Python", "Write SQL".
- Kernel starting: toolbar shows "Starting…"; cells can be edited and queued.
- Kernel stopped for inactivity: banner "The kernel was stopped after 30 min idle. Outputs are
  kept; variables are gone. `Restart and run all`".
- Limit exceeded: the cell fails with "Stopped: the kernel exceeded its memory limit (8 GB)."
- Offline: editing continues; run buttons are disabled with a tooltip.

## SCR-NB-02 — Graphical cell

**Purpose:** do one operation through a form and see the code. **Covers:** `FR-NB-020`…`-030`,
`FR-CODE`.

```
[2] ✎ Fill empty                                   ✓ 0.3 s · AM   [Form|Split|Code]
+----------------------------------+---------------------------------------------+
| Input    [ df               ▾ ]  | df = df.assign(                             |
| Column   [ age              ▾ ]  |     age=df["age"].fillna(df["age"].median())|
| Fill with[ Median           ▾ ]  | )                                           |
| Output   [ df                 ]  |                                             |
+----------------------------------+---------------------------------------------+
  ▸ df · 50,000 × 12       age: 312 empty → 0 empty
```

- Every graphical cell has `Input` (a dataframe variable or dataset) and `Output` (variable name;
  defaults to the input name for transformations).
- Column pickers list the actual columns of the input with type icons. If the input has not been
  computed yet, the form says "Run the cell above to list columns" and allows typing a name.
- Form validation before running (`FR-NB-029`): a missing column is flagged on the field.
- Below the cell, a one-line effect summary states what changed (rows, columns, empty values).
- Code edits follow the state diagram in [user-flows.md](user-flows.md#graphical-step-and-code-step).
  After conversion, the header icon becomes `</>` and the name is kept as a comment on the first line.

## SCR-NB-03 — Published notebook report

**Purpose:** let viewers read results without code. **Covers:** `FR-NB-064`.

- Shows text cells and outputs only, in a single centred column (maximum 900 px), with the
  dashboard viewer's top bar (title, favourite, export, `Edit` for editors).
- "Show code" toggle for viewers who have the run-code permission.
- Header line: "Last run 12 March 02:00 by schedule".

## SCR-ML-01 — Experiment setup (guided)

**Purpose:** go from a dataset to a training run through forms. **Covers:** `FR-ML-001`…`-003`,
`-010`…`-023`, `-030`…`-036`, `-040`.

```
+--------------------------------------------------------------------------------+
| ← | Churn prediction ✎ | Draft                      (AM) | 💬 | ⟲ | Share | ▶ Train |
+--------------------------------------------------------------------------------+
|  1 Data ✓  ──  2 Prepare ✓  ──  3 Model ●  ──  4 Train          Open as notebook |
+----------------------------------------+---------------------------------------+
| Model type                             | Architecture            12,481 params |
| ( Neural network ) ( Gradient boosting)|                                       |
| ( Random forest ) ( Logistic reg. ) …  |  Input 31                             |
|                                        |    │                                  |
| Layers                          + Add  |  Dense 128 · ReLU · dropout 0.2       |
| 1  Units [128] Act. [ReLU ▾] Drop [0.2]|    │                         4,096    |
| 2  Units [ 64] Act. [ReLU ▾] Drop [0.2]|  Dense 64 · ReLU · dropout 0.2        |
| ☑ Batch normalisation                  |    │                         8,256    |
|                                        |  Output 1 · sigmoid            65     |
| Training                               |                                       |
| Optimiser [Adam ▾]  Learning rate [1e-3]|  [Form|Split|Code]                     |
| Batch [256]  Epochs [100]              |                                       |
| ☑ Early stopping  on [val_loss ▾] patience [10]                                |
| ▸ Advanced (schedule, weight decay, seed)                                      |
| ▸ Hyperparameter search                                                        |
+----------------------------------------+---------------------------------------+
| ← Back                                              Run on: [ GPU ▾ ]  [ Train ]|
+--------------------------------------------------------------------------------+
```

| Step | Content |
|---|---|
| 1 Data | Dataset and version; task (proposed from the target's type); target column; feature list with checkbox, type, and warnings (`FR-ML-003`): "Possible leak: `cancel_date` is filled only when `churned` is true" with `Exclude` / `Keep` |
| 2 Prepare | Split settings (`FR-ML-010`); then the proposed preprocessing as a list of steps like the recipe editor's (`SCR-PREP-03`): add, remove, reorder, each with form, `Form\|Split\|Code` and a before/after preview of affected columns (`FR-ML-023`) |
| 3 Model | Model type; hyperparameter form; for neural networks the layer list and live architecture diagram with parameter counts (`FR-ML-031`…`-033`); optional hyperparameter search ranges (`FR-ML-036`) |
| 4 Train | Summary of the pipeline; where to run (kernel or background job; CPU or GPU — unavailable choices are disabled with the reason); resource estimate; `Train` |

- `Open as notebook` is available at every step and shows the same pipeline as graphical cells
  (`FR-ML-002`). Changes made in either view appear in the other. If a cell has been converted to
  code, its step in the guided view shows the code editor instead of the form.
- Each step can be revisited; a step with errors shows ⚠ in the stepper and blocks `Train`.
- For classical models, the right side shows a short description of the model and when to use it
  instead of the architecture diagram.

## SCR-ML-02 — Experiment page

**Purpose:** follow and compare runs. **Covers:** `FR-ML-060`…`-063`.

```
+--------------------------------------------------------------------------------+
| ⚗ Churn prediction · binary classification · target: churned     [ New run ▾ ] |
+--------------------------------------------------------------------------------+
| Runs | Setup | Notebook                                                        |
+--------------------------------------------------------------------------------+
| [ Filter: val_auc > 0.8 ✕ ]              Columns ▾     [ Compare (3) ] [ ⋯ ]   |
| ▢  Run     Status       Model     lr     layers  val_auc ▼  test_auc  Duration |
| ☑  #14     ● Running 62% NN       1e-3   128-64   0.871      —         4 m     |
| ☑  #12     ✓ Succeeded   NN       1e-3   64-32    0.866     0.859      3 m     |
| ☑  #9      ✓ Succeeded   GBM      0.1    —        0.861     0.853      1 m     |
| ▢  #11     ⚠ Failed      NN       1e-1   128-64   —         —          12 s    |
+--------------------------------------------------------------------------------+
| val_auc by run  ▂▃▅▅▆▇▇                                                        |
+--------------------------------------------------------------------------------+
```

- The run table has one column per parameter and metric; `Columns ▾` chooses them; any column
  sorts and filters. Running rows update live.
- Selecting 2 or more runs enables `Compare`. A registered run shows a ⬡ badge linking to its model version.
- `New run ▾`: "Change settings" (opens setup with the selected run's settings), "Re-run exactly"
  (`FR-ML-061`), "Hyperparameter search".
- A hyperparameter search appears as a collapsible group of runs with its best trial on the header row.
- **Empty:** "No runs yet. Set up the experiment and train your first model."

## SCR-ML-03 — Run page

**Purpose:** watch a training and evaluate its result. **Covers:** `FR-ML-042`…`-045`, `-060`,
`-064`…`-070`.

```
+--------------------------------------------------------------------------------+
| ← Run #14 · ● Running · epoch 62 / 100 · 4 m elapsed · ~2 m left   [ ■ Stop ]  |
| Neural network 128-64 · Adam 1e-3 · GPU 0 · data: customers v12 · by Lin       |
+--------------------------------------------------------------------------------+
| Training | Evaluation | Explanation | Parameters | Code | Artefacts | Logs     |
+--------------------------------------------------------------------------------+
|  Loss                                |  AUC                                    |
|  0.7 ┤╲                              |  0.9 ┤          ╭────────── val        |
|      │ ╲___  train                   |      │      ╭───╯                       |
|  0.3 ┤     ╲_____────── val          |  0.6 ┤ ╭────╯                           |
|      └────────────────── epoch       |      └────────────────── epoch          |
|  Best so far: epoch 55 · val_loss 0.312 · checkpoint saved                     |
|  GPU memory 3.1 / 16 GB · utilisation 84 %                                     |
+--------------------------------------------------------------------------------+
| [ Register model ]  (available when the run has succeeded)                     |
+--------------------------------------------------------------------------------+
```

| Tab | Content |
|---|---|
| Training | Live curves (train and validation on the same axes), best epoch marker, early-stopping marker, resource use |
| Evaluation | On the test split only (`FR-ML-067`). Classification: metric cards, confusion matrix, ROC and precision-recall curves, threshold slider that updates the cards and matrix. Regression: metric cards, residual and predicted-vs-actual plots. Clustering: silhouette, sizes, profiles, projection. "Break down by" column picker (`FR-ML-069`) |
| Explanation | Global importance bar chart; partial dependence per feature; a row picker to explain one prediction (`FR-ML-068`) |
| Parameters | All recorded parameters, data version, environment, seed |
| Code | The exact pipeline code of the run, read-only, with `Open as notebook` |
| Artefacts | Logged files and charts |
| Logs | Standard output of the job, live, searchable |

- `Stop` asks to confirm and states that the best checkpoint is kept.
- Queued: the header shows "Queued — position 2" with `Cancel`.
- Failed: the header shows the error in one sentence; the Logs tab opens at the failing line.
- CPU fallback: banner "No GPU was available; this run uses the CPU and will be slower."

## SCR-ML-04 — Run comparison

**Purpose:** decide which run is best. **Covers:** `FR-ML-063`.

- Columns are runs (up to 6). Sections: **Metrics** (best value per row highlighted and labelled
  "best"); **Parameters** with a "differences only" toggle, on by default; **Curves** overlaid, one
  colour per run with a legend; **Evaluation** charts side by side.
- Each run column has `Register model` and `Open run`.

## SCR-ML-05 — Registered model

**Purpose:** manage versions of an approved model. **Covers:** `FR-ML-080`…`-087`.

```
+--------------------------------------------------------------------------------+
| ⬡ churn-model                                    [ Predict ] [ Export ▾ ] [ ⋯ ] |
+--------------------------------------------------------------------------------+
| Version  Stage          Run    test_auc  Registered        By                   |
| v3       ● Production   #12    0.859     12 Mar 14:20      Lin                  |
| v2       ○ Archived     #9     0.853     10 Mar 09:11      Lin                  |
| v1       ○ Archived     #3     0.812     02 Mar 16:40      Amina                |
+--------------------------------------------------------------------------------+
| v3 · Input schema (11 columns)        | Output schema                          |
| age  integer · plan  text · …         | churned_pred boolean · churned_proba decimal |
| Pipeline: impute → one-hot → scale → neural network 64-32                      |
| Used by: 1 scheduled prediction · dataset customers_predictions                |
+--------------------------------------------------------------------------------+
```

- Changing a stage needs the promote permission and a confirmation that names what currently uses
  the production version.
- `Export ▾`: native file, ONNX (disabled with the reason when the model type does not allow it).
- `⋯`: Import a version from file (`FR-ML-086`), Share, Delete.

## SCR-ML-06 — Batch prediction dialog

**Purpose:** apply a model to a dataset. **Covers:** `FR-ML-083`, `-084`.

```
+------------------------------------------------------------+
| Predict with churn-model                                ✕  |
| Model version   [ v3 · Production               ▾ ]        |
| Input dataset   [ customers                     ▾ ]        |
|   ✓ 11 of 11 required columns found                        |
| Output dataset  [ customers_predictions           ]        |
|   Keep columns  ( All ) ( Key only: [ id ▾ ] )             |
| ☐ Include class probabilities                              |
| Run   ( Now ) ( On a schedule… ) ( After each refresh of customers ) |
|                                    [ Cancel ] [ Predict ]  |
+------------------------------------------------------------+
```

- Schema mismatch lists each problem: "Missing column `plan`", "`age` is text, expected integer",
  with `Predict` disabled.
- The output dataset inherits the row-level security status of the input (`FR-WS-046`); a note
  says so when it applies.
- After starting, a toast links to the job; on success the new dataset opens from the notification.
