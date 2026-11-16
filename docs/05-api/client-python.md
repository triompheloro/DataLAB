# Python client library

`datalab` is the Python library through which code reads and writes DataLab data, queries
measures, tracks experiments and uses models. It is the only supported way for user code to reach
the platform, and the same code runs:

- **inside DataLab** — notebook cells, Python steps, training jobs — with no configuration;
- **outside DataLab** — a script on an analyst's machine or a scheduler — with a personal API
  token (decision in [README.md](README.md)).

Package `packages/client-python`, licence AGPL-3.0-or-later like the rest, published as `datalab`.
This page fixes its public surface; signatures are indicative of names and meaning, the typed
definitions being written with the package.

## Connection

| Where | How the library finds the server |
|---|---|
| Inside a sandbox | Automatically: the sandbox provides the address of the data access listener and a short-lived token that the library refreshes. Nothing to write |
| Outside | `dl.connect(url, token=…)`, or the environment variables `DATALAB_URL` and `DATALAB_TOKEN`, or a profile file in the user's configuration directory. The token is a personal API token ([authentication.md](../04-security/authentication.md)) |

```python
import datalab as dl

dl.connect("https://datalab.example.internal", workspace="Sales")   # outside only
```

| Rule | |
|---|---|
| Two transports, one surface | Inside: `/sandbox/v1`. Outside: `/api/v1`. Request and response formats are identical ([resources.md](resources.md)); the test suite runs every function on both |
| Rights | Always the user's: the runner of the cell inside, the token's owner and scopes outside. Row-level security and masking apply in both cases |
| Workspace | Inside, the notebook's workspace. Outside, the `workspace` argument or the profile's default. Names resolve within it; `"Folder/Name"`, `"Workspace:Folder/Name"` and ids are accepted |
| Certificates | Verified with the system's authorities, or a file given by `ca_file`; verification cannot be turned off silently |
| Token handling | Never printed, never included in errors or `repr`; outside, read from the environment or the profile rather than written in scripts |

## Reading and writing data

| Function | Does |
|---|---|
| `dl.read(dataset, columns=None, where=None, limit=None, version=None, as_="pandas")` | Rows of a dataset as a dataframe. `where` is an expression of the [expression language](expression-language.md) or a filter object of [data-queries.md](data-queries.md). `as_` is `"pandas"`, `"polars"` or `"arrow"` |
| `dl.scan(dataset, …)` | A lazy reader that yields Arrow batches, for data larger than memory |
| `dl.query(model, measures, by=None, where=None, order_by=None, limit=None)` | A semantic query: measures broken down by fields, with the model's definitions, so numbers equal the dashboards' (`FR-EXPR-008`) |
| `dl.sql(text, params=None)` | SQL over the workspace's datasets, through the user SQL guard |
| `dl.write(df, name, mode="replace", description=None)` | Save a dataframe as a dataset (`FR-NB-027`). `mode`: `replace`, `append`, `error`. Applies the derived-from-secured rule (`FR-WS-046`) |
| `dl.datasets()`, `dl.dataset(name)` | List datasets; a dataset's columns, types, tags, versions and lineage |
| `dl.connection(name).sql(text, params=None)`, `.table(name, columns=None, where=None)` | Query a source through a connection; the credentials stay on the server (`FR-NB-045`) |
| `dl.secret(name)` | A workspace secret's value (`FR-NB-046`). Inside DataLab only: refused with a clear error outside |
| `dl.upload(path, name=None)` | Upload a local file as a dataset (outside), parsed on the server |
| `dl.params` | The parameters of the running notebook or job |

Large reads stream as Arrow and convert without copying where the dataframe library allows.
`dl.read` warns before loading more than a configurable number of rows into memory and suggests
`columns`, `where` or `dl.scan`.

## Display

Inside notebooks:

| Function | Does |
|---|---|
| `dl.display(obj)` | Shows a dataframe in the paged grid (`FR-NB-007`), or any object by its richest representation. The last expression of a cell is displayed automatically |
| `dl.display.chart(spec, data=None)` | Renders a [chart specification](chart-spec.md) |
| `dl.display.markdown(text)`, `dl.display.metric(label, value, delta=None)` | Formatted text; a single value card |

Outside DataLab these fall back to plain text. Matplotlib and Plotly figures display through
their own standard mechanisms.

## Machine learning

| Function | Does |
|---|---|
| `dl.ml.run(experiment, name=None, tags=None)` | Context manager opening a run (`FR-ML-035`); records code, environment, dataset versions read through `dl.read`, seed and author (`FR-ML-060`) |
| `run.log_params(dict)`, `run.log_metric(key, value, step=None)`, `run.log_metrics(dict, step=None)` | Parameters and metrics |
| `run.log_artifact(path_or_object, name=None)`, `run.log_chart(spec, data, name)` | Files and charts (`FR-ML-070`) |
| `run.save_model(model, pipeline=None, input_example=None)` | Saves the model with its fitted pipeline and inferred input and output schemas, in a safe format where the model type allows (`FR-ML-047`, `-082`) |
| `run.checkpoint(state, step)`, `run.resume()` | Checkpoints for long training (`FR-ML-044`) |
| `dl.ml.fit(model, data, …)` | The training loop used by generated neural network code: epochs, early stopping, checkpoints, live metrics, reaction to the stop signal (`FR-ML-042`, `-043`). Hand-written loops may use it or call the logging functions themselves |
| `dl.ml.register(run, name, description=None)` | Registers the run's model as a new version (`FR-ML-080`) |
| `dl.ml.load_model(name, version=None, stage=None)` | Loads a registered model with its pipeline; `.predict(df)` applies preprocessing then the model |
| `dl.ml.predict(name, dataset, output, version=None, stage="production")` | Starts a batch prediction job on the server (`FR-ML-083`) |
| `dl.ml.runs(experiment, where=None)`, `dl.ml.get_run(id)` | Query runs as a dataframe |

`dl.ml.load_model` executes model code where it is called. Inside DataLab that is a sandbox
(`FR-ML-087`). Outside, it downloads the model files to the caller's machine, which requires the
export capability and is audited as `model.downloaded`; a model flagged "contains code" asks for an
explicit `allow_code=True`.

## Jobs and documents

| Function | Does |
|---|---|
| `dl.jobs.refresh(dataset, wait=True)` | Refresh a dataset |
| `dl.jobs.run_notebook(notebook, params=None, wait=True)` | Run a notebook as a job |
| `dl.jobs.get(id)`, `dl.jobs.list(…)`, `job.wait()`, `job.cancel()`, `job.logs()` | Follow jobs |
| `dl.documents.export(obj, path)`, `dl.documents.import_(path, folder=None)` | The text file format ([file-format.md](file-format.md)), for Git workflows |
| `dl.objects.list(…)`, `dl.objects.get(…)` | Browse the catalogue |

## Errors

Every failure raises a subclass of `dl.Error` carrying the server's `code`, message and
`reference` ([conventions.md](conventions.md)): `dl.NotFound`, `dl.PermissionDenied`,
`dl.NoDataAccess`, `dl.InvalidExpression`, `dl.QueryTimeout`, `dl.QueryTooLarge`,
`dl.QuotaExceeded`, `dl.Conflict`, `dl.Unavailable`. Messages are the server's, in the user's
language. The library retries idempotent requests on connection failures and on 429 and 503,
honouring `Retry-After`, and sends an idempotency key on retried creations.

## Script export

A recipe or notebook exported as a script (`FR-CODE-008`) is ordinary Python that imports
`datalab`, pandas or Polars and the other open-source libraries of the environment. It runs:

- outside DataLab against the server, with a token: dataset access goes through `dl.read` and
  keeps permissions;
- fully offline, when the user passes `--local data/`: `dl.read("Sales")` then reads
  `data/Sales.parquet` and `dl.write` writes there; tracking calls log to a local folder. This
  mode needs no server and is what makes the exported script independent of DataLab.

The header of an exported script states the source document, its version, the environment's
package versions and the datasets it reads.

## Compatibility

| Topic | Rule |
|---|---|
| Python versions | The versions supported upstream when a DataLab release is made; fixed per release in the quality phase |
| Dependencies | Required: an HTTP client and Arrow. Optional extras: `datalab[pandas]`, `datalab[polars]`, `datalab[ml]`. All under licences allowed by [ADR-0018](../02-architecture/adr/0018-open-source-components-only.md) |
| Server and library versions | The library works with servers of the same major version; it reads `GET /api/v1/meta` and gives a clear message when a function needs a newer server |
| Stability | Public surface under semantic versioning; a deprecated function warns for at least two minor releases |
| Typing and documentation | Fully typed; every public function has a docstring with an example, which is also what the notebook's hover help shows (`FR-NB-011`) |
