# WP-S4 — Spike: GPU training inside the sandbox

| | |
|---|---|
| Milestone | Spikes |
| Depends on | WP-M1-02 |
| Core area (tests first) | No — disposable code |
| Sensitive paths | Yes — may change ADR-0010 and the sandbox isolation table |

## Goal
Know which isolation level a GPU sandbox can have on real hardware: whether the default sandbox
runtime works with an NVIDIA GPU and PyTorch, at what cost, and what the fallback isolation is
worth if it does not.

## Requirements covered
None delivered. Verifies the feasibility of `NFR-SEC-020` for GPU workloads, `FR-ML-045`,
`FR-NB-049`.

## Read first
- [sandbox.md](../../02-architecture/sandbox.md) — "Isolation" (including the GPU paragraph),
  "Launcher", "Training jobs".
- [application-security.md](../../04-security/application-security.md) — "Sandbox hardening
  checklist".
- [threat-model.md](../../04-security/threat-model.md) — sandbox threats (`T-SBX`).
- [ADR-0010](../../02-architecture/adr/0010-sandbox-for-user-code.md),
  [ADR-0018](../../02-architecture/adr/0018-open-source-components-only.md).
- [roadmap README](../README.md) — "Spikes".

## Scope
- A sandbox container built by hand with the controls of the isolation table, started with the
  default runtime, with and without a GPU; then with the fallback (standard runtime, seccomp
  profile, user namespaces).
- A fixed PyTorch training workload on tabular data, run unsandboxed, in the default-runtime
  sandbox and in the fallback sandbox: wall-clock time, GPU utilisation, data-loading throughput.
- The 13 checks of the hardening checklist executed by hand from inside each sandbox variant, and
  the result recorded for each.
- CPU-only overhead of the default runtime on a data-preparation workload (pandas and Polars) and
  on kernel start time, since it affects `NFR-PERF-010`.
- The report.

## Out of scope
- The launcher service (WP-M1-23).
- Multi-GPU and GPU sharing.

## Allowed paths
`spikes/S4/`, `docs/02-architecture/spikes/S4.md`, `docs/07-roadmap/backlog.md` (status).

## Contracts
None.

## Acceptance criteria
1. The report states the hardware, driver, container toolkit, runtime and library versions used.
2. For each sandbox variant: training time relative to unsandboxed, and pass or fail for each of
   the 13 hardening checks.
3. It states whether "within 10% of unsandboxed speed" is met with the default runtime on GPU.
4. It recommends the isolation level for GPU sandboxes and for CPU sandboxes, and writes the
   resulting change to sandbox.md and ADR-0010 as a diff in the report.
5. It states kernel start time in each variant.

## Tests expected
- The hardening checks as scripts that WP-M1-23 turns into the automated security suite.

## Notes
- Needs a machine with an NVIDIA GPU, operated by the project owner. Without it this spike is
  `blocked`, and M1 proceeds with CPU sandboxes only; WP-M6-09 cannot start until it is done.
- The NVIDIA driver and CUDA libraries are installed by the operator and never committed or
  redistributed.
