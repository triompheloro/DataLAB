# ADR-0011 — Jupyter kernel protocol for notebook execution

**Status:** Accepted

## Context

Notebooks must run real Python with the usual libraries, import and export `.ipynb` (`FR-NB-060`), and later support other languages (`FR-NB-013`).

## Decision

Kernels are standard Jupyter kernels (`ipykernel`) driven through the Jupyter messaging protocol by DataLab's own notebook gateway. DataLab does not embed the Jupyter server or its user interface.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Embed JupyterLab | Its document model, collaboration, permissions and interface conflict with DataLab's; graphical cells and row-level security would be bolted on |
| Custom execution protocol | Loses rich output conventions, interrupts and other kernels |

## Consequences

Rich outputs, interrupts and completion work as users expect. The gateway must implement the relevant parts of the protocol and sanitise outputs.
