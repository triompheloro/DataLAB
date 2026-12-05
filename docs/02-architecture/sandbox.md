# Sandbox: running user code

Notebook cells, Python steps and expressions, training jobs, uploaded-file parsing and model
loading all execute code or data that DataLab does not control. They run in **sandboxes**
(`NFR-SEC-020`). Decision: [ADR-0010](adr/0010-sandbox-for-user-code.md).

## Sandbox kinds

| Kind | Lifetime | Started for | Image |
|---|---|---|---|
| Kernel | Minutes to hours; stopped when idle (`FR-NB-047`) | A notebook | Environment image |
| Training job | Until the job ends or its time limit | A run launched as a background job | Environment image |
| Task | Seconds; pooled and reused per workspace and environment | Python step or expression, file parsing, model loading, batch prediction | Environment image, or the minimal parser image |
| Environment build | Minutes | Building an environment image from a package list | Builder image |

## Isolation

Every sandbox is a container created by the launcher from a fixed template. User input never
reaches the container configuration except through validated, bounded values (image reference from
the environments table, resource numbers within quota).

| Control | Setting |
|---|---|
| Runtime | gVisor (`runsc`) by default: system calls are handled by a user-space kernel, not the host's |
| User | Non-root, fixed unprivileged user id; no new privileges; all Linux capabilities dropped |
| File system | Read-only image; writable scratch volume with a size limit, deleted with the sandbox |
| Network | A network of its own per task sandbox, internal (no route out, none to internal services), which only the sandbox and the API service are on; one allowed destination: the sandbox listener of the API service (plain HTTP, since a sandbox holds no certificate). External destinations only if allow-listed by the platform administrator, through an egress proxy (`FR-NB-044`) |
| Resources | CPU, memory, process count, open files and wall-clock limits from the workspace quota (`FR-WS-025`) |
| Host | No host mounts, no container runtime socket, no devices except an assigned GPU. One exception: the parser sandbox (WP-M2-03) gets two sub-paths of the storage volume, `/input` (read-only, a hard link to the raw upload) and `/output` (writable, empty), built by the launcher from validated ids only and removed after the run |
| Between sandboxes | No shared volume, no network path between sandboxes: each has a network of its own, made and removed by the launcher with the sandbox |
| Secrets | None in the image or environment except one short-lived sandbox token |

**GPU.** GPU sandboxes get one GPU device through the NVIDIA container toolkit. gVisor's GPU
support is validated by spike S4. If it does not hold for the target driver versions, GPU sandboxes
fall back to the standard runtime with a seccomp profile and user namespaces, and the system health
page states which isolation level each sandbox class has. A GPU is assigned to one sandbox at a time.
The NVIDIA driver and CUDA libraries are the only non-open-source software DataLab can use; they
are optional and installed by the operator, never shipped in the release
([ADR-0018](adr/0018-open-source-components-only.md)).

## Launcher

The launcher is the only service with access to the container runtime. Its interface is small and
typed:

```
create(kind, environment_id, resources, token) -> sandbox_id
stop(sandbox_id)
status(sandbox_id) -> state, resource usage
list(workspace_id) -> sandboxes
```

It accepts calls only from the API service and the worker, checks quotas, applies the template for
the kind, and labels containers with workspace, user and object for accounting and audit. It never
passes through arbitrary runtime options. A second implementation for Kubernetes (pods with the
same controls) is planned for R2; the interface is the same.

## Data access from a sandbox

```mermaid
sequenceDiagram
    participant C as User code (sandbox)
    participant L as datalab client library
    participant A as API service · data access
    participant Q as Query service
    C->>L: datalab.read("sales", columns=[…], where=…)
    L->>A: POST /sandbox/v1/query (sandbox token)
    A->>A: token → user, workspace, object,<br/>build security context, audit
    A->>Q: rows query + security context
    Q->>Q: security rewrite, execute
    Q-->>A: Arrow stream
    A-->>L: Arrow stream
    L-->>C: DataFrame (pandas or Polars)
```

- The **sandbox token** is created by the API service when the sandbox starts, is bound to one
  user, one workspace and one object (notebook or job), lasts 15 minutes and is renewed by the
  launcher while the sandbox lives. It is valid only on the sandbox endpoints. The API service
  chooses the sandbox's identifier, so that the token can name it, and accepts the token only
  while that sandbox lives: stopping the sandbox ends the token's use at once. A task sandbox lasts
  seconds, so it never needs renewal; how a new token reaches a kernel or a job that outlives its
  first one is decided with the first of them (WP-M5-01, WP-M6-09).
- In a **shared notebook**, the kernel's token is that of the user who runs the cell: the gateway
  swaps the active token before each execution, so data access is always authorised as the person
  who asked (`FR-NB-043`). Variables already in memory remain visible to all editors; the notebook
  shows a notice when editors have different data access to a dataset it has loaded.
- **Connections** are used by name: the client library asks the API service to run the query; the
  credentials never enter the sandbox (`FR-NB-045`).
- **Secrets** are fetched by name through the same endpoint and registered with the output filter,
  which masks their values in cell outputs (`FR-NB-046`).
- **Writing** a dataset (`FR-NB-027`) uploads an Arrow stream; the API service applies the
  derived-from-secured rule (`FR-WS-046`).

## Notebook kernels

- Kernels speak the Jupyter kernel protocol ([ADR-0011](adr/0011-jupyter-kernel-protocol.md)).
  Inside the sandbox, a small agent starts `ipykernel` and exposes the protocol's channels over a
  single authenticated WebSocket to the API service's notebook gateway. The browser never connects
  to a sandbox directly.
- Outputs pass through the gateway, which sanitises HTML, masks secrets, stores large outputs in
  file storage and enforces output size limits.
- Rich outputs are rendered in the browser inside a sandboxed frame served from a separate origin
  (`NFR-SEC-010`).
- Completion, signature help and linting requests go to the kernel and to a language server
  running in the same sandbox.

## Training jobs

```mermaid
sequenceDiagram
    participant U as Editor
    participant A as API service
    participant W as Worker
    participant L as Launcher
    participant T as Training sandbox
    U->>A: start run (pipeline code, settings, resources)
    A->>A: create RUN and JOB (queued), pin dataset version
    W->>W: admission: quotas, GPU free?
    W->>L: create(training, environment, resources, token)
    L->>T: start container
    T->>A: fetch pipeline code and data (data access API)
    loop each epoch
        T->>A: log metrics, heartbeat
        A-->>U: live update (server-sent events)
        T->>A: upload checkpoint
    end
    T->>A: upload model + fitted pipeline, final metrics
    A->>A: JOB succeeded, RUN complete
    L->>T: remove container
```

- **Survives restarts (`FR-ML-041`):** job state is in PostgreSQL; the sandbox keeps running if the
  API service or worker restarts. If the sandbox itself is lost, the worker re-queues the job and
  the training resumes from the last uploaded checkpoint (`FR-ML-044`).
- **Stop (`FR-ML-043`):** the worker signals the sandbox; the training loop provided by the client
  library catches the signal, uploads the best checkpoint as the model and exits.
- **Queue (`FR-ML-046`):** jobs are admitted in order within each workspace's concurrency limit;
  GPUs are a counted resource.
- **Hyperparameter search (`FR-ML-036`):** one parent job expands into child runs executed
  sequentially or in parallel within the quota.

## Experiment tracking and models

Tracking is built into DataLab ([ADR-0012](adr/0012-native-experiment-tracking.md)). The client
library exposes:

```python
import datalab as dl

with dl.ml.run(experiment="Churn prediction") as run:
    run.log_params({...})
    run.log_metric("val_loss", 0.31, step=epoch)
    run.log_artifact("confusion.png")
    run.save_model(model, pipeline=pipeline)   # with input/output schema inferred
```

Generated machine learning code uses exactly these calls, so hand-written code is tracked the same
way (`FR-ML-035`).

**Model storage and safety.** Model files can contain executable content, so:

- Models are saved in formats without arbitrary code execution wherever the model type allows:
  `safetensors` for PyTorch weights plus the architecture as code, and a restricted, audited
  persistence format for scikit-learn objects. ONNX export is produced when possible (`FR-ML-085`).
- Custom models that need Python pickling are flagged "contains code" in the registry.
- Whatever the format, a model is only ever loaded in a task sandbox (`FR-ML-087`): batch
  prediction streams input rows to the sandbox and receives predictions back.

## Environments

- An environment is a container image built from the base data science image plus a package list
  (`FR-NB-042`). Builds run in a build sandbox with network access limited to the configured
  package repository.
- The base image and default environment are shipped with the release, so a fresh offline install
  can run notebooks immediately (`NFR-OPS-002`).
- A run records its environment's image digest, which is what makes it reproducible (`FR-ML-061`).

## Accounting

The launcher reports CPU seconds, peak memory and GPU seconds per sandbox to the API service,
which aggregates them per workspace for quotas and the usage screen (`FR-WS-026`).
