# ADR-0018 — Only fully open-source components, with no paid edition required

**Status:** Accepted

## Context

DataLab is AGPL-3.0-or-later and runs on the user's own machines. It must be installable and usable in full without paying anyone and without licence risk (`NFR-MNT-001`).

## Decision

A component may be bundled, linked or required at run time only if all of the following hold:

1. Its licence is approved by the Open Source Initiative and compatible with AGPL-3.0-or-later: MIT, BSD, ISC, Apache-2.0, MPL-2.0, PostgreSQL, LGPL, GPL-3.0, AGPL-3.0, and SIL OFL for fonts.
2. Not allowed: GPL-2.0-only, SSPL, Business Source Licence, Elastic Licence, Commons Clause, "source-available" or proprietary licences.
3. Every feature DataLab relies on is in the open-source edition. A project whose needed features sit in a paid or "enterprise" edition is treated as not open source.
4. No component requires an account, a licence key, a usage fee or a call to its vendor at run time.
5. The licence is recorded in a generated third-party notice file shipped with the product and shown in the administration area (`FR-WS-080`).

A continuous integration job (`tools/licence-check`) reads the lock files of all three ecosystems and the base images, and fails the build on any licence outside the allowed list. An exception needs a new decision record.

## Known exceptions and watch points

| Item | Situation | Handling |
|---|---|---|
| NVIDIA GPU driver and CUDA libraries | Proprietary, free of charge; no open-source equivalent for GPU training with PyTorch | Optional. The default images are CPU-only and fully open source. The GPU sandbox image is built by the operator with `datalab build-gpu-image`, which downloads the CUDA build of PyTorch; DataLab does not redistribute it |
| Docker | Docker Engine and the Compose plugin are Apache-2.0; Docker Desktop is a commercial product | Documentation targets Docker Engine on Linux; Podman is tested as an alternative |
| SQL Server connector | Microsoft's ODBC driver is proprietary | Use an open-source driver (FreeTDS-based) |
| MySQL connector | Oracle's connector is GPL-2.0-only | Use an MIT-licensed driver |
| Redis | Left open-source licensing in 2024 | Valkey (BSD-3-Clause) is used instead ([ADR-0005](0005-postgresql-and-valkey.md)) |
| Data grid and spreadsheet components | Several popular ones are commercial or open-core | In-house grid unless an open-source core passes rule 3 ([ADR-0006](0006-react-frontend.md)) |

## Alternatives considered

| Alternative | Why not |
|---|---|
| Allow free-of-charge proprietary components | Terms can change; redistribution inside an AGPL product is legally unclear |
| Allow open-core components | Features move to paid editions over time |

## Consequences

Some components are written in-house where the best-known option is commercial. GPU use is the one place where a proprietary component remains, and it is opt-in.
