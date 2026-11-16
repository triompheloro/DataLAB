# ADR-0010 — All user code runs in gVisor-isolated containers started by a dedicated launcher

**Status:** Accepted

## Context

Notebooks, Python steps and expressions, training jobs, file parsing and model loading execute untrusted code or parse untrusted data (`NFR-SEC-020`). They need real Python with native libraries and a GPU.

## Decision

User code runs only in containers on an isolated network, with the gVisor runtime, no privileges, resource limits and a short-lived token as their only credential. A single launcher service holds container-runtime access and exposes a narrow typed interface. Details in [sandbox.md](../sandbox.md).

## Alternatives considered

| Alternative | Why not |
|---|---|
| Run in the service process with restricted Python | Not a security boundary |
| WebAssembly Python in the browser | Cannot run PyTorch on a GPU or reach 100 million rows |
| One virtual machine per sandbox | Strongest isolation, but heavy start-up and GPU sharing complexity on a single server; may be offered later for high-assurance deployments |
| Standard container runtime only | Shares the host kernel's full system-call surface with untrusted code |

## Consequences

Access to the container runtime is the most sensitive privilege in the system and is confined to the launcher. GPU isolation depends on spike S4; the fallback is a hardened standard runtime, disclosed on the health page.
