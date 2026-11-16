# User stories

End-to-end stories with acceptance criteria. Each becomes at least one automated end-to-end test
(`NFR-MNT-003`). Personas are defined in [personas.md](../00-vision/personas.md).

## US-001 — First dashboard from a file

**As** Amina, **I want** to turn a CSV file into a shared dashboard **so that** my team can explore it.

Covers: `FR-PREP-001`, `-002`, `-021`, `-060`; `FR-DASH-003`, `-040`, `-042`, `-060`, `-061`.

- Given a signed-in editor, when she uploads `sales.csv` (1 million rows), then a preview with detected column types appears and she can correct a type.
- When she publishes the recipe, then a dataset `sales` exists in the workspace.
- When she creates a dashboard on `sales` and drags `Region` and `Amount` onto the canvas, then a bar chart of amount by region appears with real data.
- When she adds a date range filter and selects a bar, then the other visuals on the page are filtered.
- When she publishes and shares with the group `Sales team`, then a member of that group can open the dashboard and cannot edit it.

## US-002 — Clean data with graphical steps and adjust the code

**As** Amina, **I want** to clean a table through forms and adjust the generated code when the form is not enough.

Covers: `FR-PREP-020`…`-026`, `-040`…`-047`; `FR-CODE-001`…`-007`.

- Given a recipe on a database table, when she removes duplicates, fills empty `Country` with "Unknown" and joins a second table, then three steps appear in the list and the preview updates after each.
- When she opens the code view of the fill step, then readable SQL is shown.
- When she edits a constant in that SQL and saves, then the form shows the new constant.
- When she rewrites the SQL into something the form cannot represent and confirms, then the step becomes a code step and the recipe still runs.
- When she disables the join step, then later steps that use its columns show an error naming the missing column.

## US-003 — One measure, same number everywhere

**As** Amina, **I want** a measure defined once to give the same value in every module.

Covers: `FR-MODEL-003`, `-006`, `-011`; `FR-EXPR-001`, `-007`, `-008`; `FR-SHEET-022`, `-063`; `FR-NB-043`.

- Given a model with `orders` related to `customers`, when she defines `Total revenue = SUM(orders[Amount])`, then the measure is available in the field list.
- When the measure is shown by `customers[Region]` in a dashboard visual, in a sheet pivot table and through the client library in a notebook, then the three results are identical.
- When she rewrites the measure in Python (pandas style) with the same meaning, then the three results are unchanged.
- When she renames the column `Amount`, then the measure's expression is updated and all three still work.

## US-004 — Explore a large dataset like a spreadsheet

**As** Marc, **I want** to open the data behind a dashboard in a grid and build a pivot table without code.

Covers: `FR-DASH-045`; `FR-SHEET-004`, `-060`…`-065`; `NFR-PERF-006`, `-008`.

- Given the reference dataset (100 million rows), when he opens it in a dataset view, then the first rows appear within the target time and scrolling to the end stays fluid.
- When he filters a column and sorts another, then the result reflects the full data, not a sample.
- When he inserts a pivot table with `Region` in rows and `Total revenue` in values, then totals match the dashboard.
- When he exports to Excel without the export permission, then the action is refused with an explanation.

## US-005 — Notebook with graphical cells and code

**As** Lin, **I want** to mix graphical cells and my own Python in one notebook.

Covers: `FR-NB-001`…`-009`, `-020`…`-030`, `-040`…`-045`.

- Given a new notebook, when she adds a "load data" graphical cell for dataset `sales` and runs it, then a dataframe appears in a paged grid.
- When she chooses "chart" from the dataframe's menu, then a chart cell is inserted below with the dataframe as input.
- When she switches a graphical cell to code view, then the generated Python is shown and running it as a code cell gives the same output.
- When she writes a code cell that uses the dataframe produced by a graphical cell, then it runs.
- When her code tries to open a network connection, then it fails with a message saying network access is disabled.
- When she exports to `.ipynb` and opens it in Jupyter, then all cells are present as code or Markdown.

## US-006 — Train a neural network without writing code

**As** Amina, **I want** to train a neural network on a table through forms.

Covers: `FR-ML-001`…`-003`, `-010`…`-014`, `-031`…`-034`, `-040`…`-047`, `-060`, `-064`.

- Given a dataset with a binary target, when she starts an experiment and chooses the target, then the system proposes the classification task and warns about a column that leaks the target.
- When she accepts the proposed preprocessing (imputation, one-hot encoding, scaling, stratified split), then each is a step with a before/after comparison.
- When she configures a network of three layers in the form, then an architecture diagram with parameter counts is shown.
- When she starts training as a background job and closes the browser, then on return the job has continued and the learning curves are complete.
- When training ends, then the run shows accuracy, AUC and a confusion matrix computed on the test split.
- When she opens the generated notebook, then the same pipeline appears as graphical cells whose code is plain PyTorch.

## US-007 — Custom model, compare, register, predict

**As** Lin, **I want** to train my own PyTorch model, compare runs, and publish predictions for analysts.

Covers: `FR-ML-035`, `-036`, `-060`…`-063`, `-080`…`-084`; `FR-PREP-067`.

- Given the notebook of US-006, when she replaces the model cell's code with her own architecture, then the cell becomes a code cell and training still records a run.
- When she launches a random search of 20 trials, then 20 runs appear in the experiment and can be sorted by validation metric.
- When she selects three runs, then their parameters and learning curves are compared side by side.
- When she registers the best run as `churn-model` and promotes it to production, then a version exists with its input schema and the promotion appears in the audit log.
- When she runs batch prediction on dataset `customers`, then a dataset `customers_predictions` exists and Amina can add it to a dashboard.
- When she re-runs an old run, then the same data version, code and seed are used and the metrics match within numerical tolerance.

## US-008 — Each region sees only its rows

**As** Sofia, **I want** each sales manager to see only their region, in every module.

Covers: `FR-WS-040`…`-046`, `FR-WS-036`, `-037`.

- Given dataset `sales` and a rule `[Region] = USERATTRIBUTE("region")`, when Marc (region "West") opens the dashboard, then every visual shows West only.
- When Marc opens the dataset in a sheet, queries it in a notebook, exports it or calls the API, then he gets West rows only.
- When a user with no matching rule opens the dashboard, then visuals show no data and a message explains why.
- When Sofia uses "view as Marc", then she sees what Marc sees and the action is in the audit log.
- When Marc saves a dataframe read from `sales` as a new dataset, then that dataset is private to him and flagged as derived from secured data.

## US-009 — Edit together

**As** Amina and Lin, **we want** to work in the same document at the same time.

Covers: `FR-COLLAB-001`…`-010`, `FR-VER-001`, `-002`.

- Given both have a dashboard open in edit mode, when Amina moves a visual, then Lin sees it move within 1 s and sees Amina's selection marker.
- When both change the title of the same visual at the same moment, then both end with the same title.
- When Lin loses her connection, edits, and reconnects, then her changes are merged and nothing of Amina's is lost.
- When Amina presses undo, then only her own last change is undone.
- When Lin comments on a visual mentioning Amina, then Amina receives a notification that opens the visual.
- When they restore yesterday's version, then a new version is created and the previous state remains in history.
- Given a shared notebook, when Lin runs a cell, then Amina sees the output appear and the cell shows Lin as the runner.

## US-010 — Scheduled refresh end to end

**As** Amina, **I want** data, predictions and dashboards to update every night without me.

Covers: `FR-PREP-062`…`-066`; `FR-ML-084`; `FR-WS-060`…`-064`; `FR-DASH-064`.

- Given a daily schedule at 02:00 on dataset `orders`, when the time comes, then the refresh runs and readers see the old data until it completes.
- When the refresh succeeds, then the dependent dataset and the chained batch prediction run in order.
- When the source database is unreachable, then the job is retried, the previous extract stays in use, and Amina is notified with the driver's error.
- When she opens the dashboard in the morning, then each visual shows the time of the last successful refresh.

## US-011 — Install and operate

**As** Jonas, **I want** to install DataLab on a server with no internet access and keep it safe.

Covers: `NFR-OPS-001`…`-004`, `NFR-REL-004`…`-006`, `NFR-SEC-035`, `FR-WS-082`.

- Given a Linux server without internet and the offline archive, when he runs the install command, then DataLab is reachable over HTTPS within 15 minutes and asks him to create the first administrator.
- When he inspects network traffic during use, then no request leaves the server.
- When he runs the backup command, then restores it on a second machine, then all workspaces, documents, datasets and models are present.
- When he upgrades to a newer version and the upgrade fails, then he can roll back and data is intact.

## US-012 — Audit an access

**As** Sofia, **I want** to know who accessed a sensitive dataset last month.

Covers: `FR-WS-050`…`-054`, `FR-PREP-068`.

- Given the audit log, when she filters by dataset `salaries` and a date range, then she sees each access with user, time, action and access path.
- When she exports the result, then the file holds the same entries and no data values.
- When a user without the sensitive-column permission opens `salaries`, then column `Salary` is masked and the access is logged.
