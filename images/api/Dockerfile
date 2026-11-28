# SPDX-License-Identifier: AGPL-3.0-or-later
# The API service (deployment.md, "Topology"). Also runs the one-shot `migrate` service.
# Non-root, read-only root file system (NFR-SEC-032): nothing is written outside /tmp.

FROM ghcr.io/astral-sh/uv:0.13.8@sha256:5cc1805e2426484abca4ad46ea783bab281fdb225fd82d8ce6d66a81254bac85 AS uv

# The Rust toolchain that builds `datalab-core`, the document core (rust-toolchain.toml pins the
# same version). Only the build stage takes it: the image holds the built extension, no compiler.
FROM rust:1.100.0-slim-trixie@sha256:3b199fd6db7d709274df56565b8f4003f9e30d7bfcff9d53148c86053b7855e2 AS rust

FROM python:3.14-slim-trixie@sha256:9aaa474097d094040649f2162a627c0049b408f52138d980916788d80f04802f AS build
COPY --from=uv /uv /usr/local/bin/uv
COPY --from=rust /usr/local/cargo /usr/local/cargo
COPY --from=rust /usr/local/rustup /usr/local/rustup
# The linker that Rust needs, which the Python image does not have.
RUN apt-get update \
    && apt-get install --yes --no-install-recommends gcc libc6-dev \
    && rm -rf /var/lib/apt/lists/*
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    CARGO_HOME=/usr/local/cargo RUSTUP_HOME=/usr/local/rustup PATH=/usr/local/cargo/bin:$PATH
WORKDIR /src
COPY pyproject.toml uv.lock Cargo.toml Cargo.lock ./
COPY services services
COPY packages/client-python packages/client-python
COPY packages/core-wasm/crate packages/core-wasm/crate
COPY crates crates
# The test-only `scratch` document kind is for the development and CI builds (#155, decision 5):
# the image is built without it, so that the production build knows no kind yet (#158, decision 8).
# The build fails if the setting is not there to remove, and again if the kind is still in.
# DL_TEST_KINDS=scratch keeps the kind: only the stack that the stack tests install passes it,
# until a real kind exists (#158, decision 20); the default, `off`, is the production build.
ARG DL_TEST_KINDS=off
RUN case "$DL_TEST_KINDS" in off|scratch) ;; *) echo "DL_TEST_KINDS: must be off or scratch" >&2; exit 2 ;; esac \
    && grep -q '^features = \["scratch"\]$' crates/dl-py/pyproject.toml \
    && if [ "$DL_TEST_KINDS" = off ]; then \
         sed -i '/^features = \["scratch"\]$/d' crates/dl-py/pyproject.toml \
         && ! grep -q scratch crates/dl-py/pyproject.toml; \
       fi
RUN uv sync --frozen --no-dev --no-editable --package datalab-api --python /usr/local/bin/python3 \
    && if [ "$DL_TEST_KINDS" = off ]; then expected="[]"; else expected="['scratch']"; fi \
    && test "$(/src/.venv/bin/python -c 'import datalab_core; print(datalab_core.kinds())')" = "$expected" \
    && rm -rf /root/.cache

FROM python:3.14-slim-trixie@sha256:9aaa474097d094040649f2162a627c0049b408f52138d980916788d80f04802f
# One identity for every DataLab container, which owns its part of the secrets volume.
RUN groupadd --gid 10001 datalab \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin datalab \
    && mkdir -p /run/secrets/datalab /var/lib/datalab/storage /var/lib/datalab/audit \
    && chown datalab:datalab /run/secrets/datalab /var/lib/datalab/storage /var/lib/datalab/audit \
    && chmod 0700 /run/secrets/datalab
COPY --from=build /src/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10001:10001
EXPOSE 8000 9100
HEALTHCHECK --interval=10s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-m", "datalab_api.healthcheck"]
CMD ["python", "-m", "datalab_api"]
