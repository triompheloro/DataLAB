# SPDX-License-Identifier: AGPL-3.0-or-later
# The sync service (deployment.md, "Topology"; #158, decisions 18 and 20). A Rust binary in a
# minimal image: non-root, read-only root file system (NFR-SEC-032), nothing written anywhere.

# The Rust toolchain of rust-toolchain.toml. Only the build stage holds a compiler.
FROM rust:1.100.0-slim-trixie@sha256:3b199fd6db7d709274df56565b8f4003f9e30d7bfcff9d53148c86053b7855e2 AS build
# `off` builds the service without the test-only `scratch` document kind, which is what is
# published; the stack that the stack tests install passes `scratch` (#158, decision 20).
ARG DL_TEST_KINDS=off
WORKDIR /src
COPY Cargo.toml Cargo.lock ./
COPY crates crates
COPY packages/core-wasm/crate packages/core-wasm/crate
RUN case "$DL_TEST_KINDS" in \
      off) features="" ;; \
      scratch) features="--features scratch" ;; \
      *) echo "DL_TEST_KINDS: must be off or scratch" >&2; exit 2 ;; \
    esac \
    && cargo build --release --locked --package dl-sync $features \
    && if [ "$DL_TEST_KINDS" = off ]; then test -z "$(/src/target/release/dl-sync kinds)"; \
       else test "$(/src/target/release/dl-sync kinds)" = scratch; fi

FROM debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0
# One identity for every DataLab container, which owns its part of the secrets volume.
RUN groupadd --gid 10001 datalab \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin datalab \
    && mkdir -p /run/secrets/datalab \
    && chown datalab:datalab /run/secrets/datalab \
    && chmod 0700 /run/secrets/datalab
COPY --from=build /src/target/release/dl-sync /usr/local/bin/dl-sync
USER 10001:10001
EXPOSE 8081 9101
HEALTHCHECK --interval=5s --timeout=6s --start-period=20s --retries=5 \
    CMD ["/usr/local/bin/dl-sync", "healthcheck"]
ENTRYPOINT ["/usr/local/bin/dl-sync"]
