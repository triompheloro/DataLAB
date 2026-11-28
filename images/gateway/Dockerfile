# SPDX-License-Identifier: AGPL-3.0-or-later
# The gateway (ADR-0017): TLS for browsers, refusal of addresses outside the allowed ranges,
# routing to the services. Non-root on unprivileged ports, published as 443 and 80.
# The web application, built with the Node.js and pnpm versions of the repository (#85,
# decision 12): only its static files go into the gateway.
# The WebAssembly build of the document core, which the web application loads (#155, decision 3;
# #166, decision 12). Only its two files go into the web stage. `off` is what is published; the
# stack that the stack tests install passes `scratch`, as for the API and sync images.
FROM rust:1.100.0-slim-trixie@sha256:3b199fd6db7d709274df56565b8f4003f9e30d7bfcff9d53148c86053b7855e2 AS wasm
ARG DL_TEST_KINDS=off
WORKDIR /src
RUN rustup target add wasm32-unknown-unknown \
    && cargo install wasm-bindgen-cli --version =0.2.130 --locked
COPY Cargo.toml Cargo.lock ./
COPY crates crates
COPY packages/core-wasm/crate packages/core-wasm/crate
RUN case "$DL_TEST_KINDS" in \
      off) features="" ;; \
      scratch) features="--features scratch" ;; \
      *) echo "DL_TEST_KINDS: must be off or scratch" >&2; exit 2 ;; \
    esac \
    && cargo build --release --locked --target wasm32-unknown-unknown --package dl-wasm $features \
    && wasm-bindgen --target web --out-dir /pkg --out-name core \
         target/wasm32-unknown-unknown/release/dl_wasm.wasm \
    && if [ "$DL_TEST_KINDS" = off ]; then ! grep -q scratch /pkg/core_bg.wasm; \
       else grep -q scratch /pkg/core_bg.wasm; fi

FROM python:3.14-slim-trixie@sha256:9aaa474097d094040649f2162a627c0049b408f52138d980916788d80f04802f AS web
# `scratch` includes the test-only document editor in the bundle; the published build does not
# (tools/check_web_build.py asserts it).
ARG DL_TEST_KINDS=off
WORKDIR /src
COPY .node-version package.json pnpm-lock.yaml pnpm-workspace.yaml tsconfig.base.json ./
COPY tools/setup/node.sha256 tools/setup/node.sha256
COPY images/gateway/fetch_node.py /usr/local/bin/fetch_node.py
# Node.js needs libatomic, which the slim image lacks; nothing of this stage but the built files
# reaches the gateway.
RUN apt-get update && apt-get install --yes --no-install-recommends libatomic1 \
    && rm -rf /var/lib/apt/lists/*
RUN python3 /usr/local/bin/fetch_node.py /src /opt/node
ENV PATH=/opt/node/bin:$PATH
RUN npm install --global --no-fund --no-audit "pnpm@$(sed -nE 's/.*"packageManager": "pnpm@([^"]+)".*/\1/p' package.json)"
COPY apps/web/package.json apps/web/package.json
COPY packages/ui/package.json packages/ui/package.json
COPY packages/api-client/package.json packages/api-client/package.json
COPY packages/core-wasm/package.json packages/core-wasm/package.json
RUN pnpm install --frozen-lockfile --filter "@datalab/web..."
COPY apps/web apps/web
COPY packages/ui packages/ui
COPY packages/api-client packages/api-client
COPY packages/core-wasm/tsconfig.json packages/core-wasm/tsconfig.json
COPY packages/core-wasm/src packages/core-wasm/src
COPY --from=wasm /pkg target/core-wasm/pkg
RUN DL_TEST_KINDS="$DL_TEST_KINDS" pnpm --filter @datalab/web build \
    && if [ "$DL_TEST_KINDS" = off ]; then ! grep -rq datalab-scratch-editor apps/web/dist; fi

FROM caddy:2.10-alpine@sha256:4c6e91c6ed0e2fa03efd5b44747b625fec79bc9cd06ac5235a779726618e530d
# The image's binary carries the capability to bind low ports; the gateway listens on high ports
# and runs with no capability, so a plain copy of the binary replaces it.
RUN cp /usr/bin/caddy /usr/bin/caddy.plain && mv -f /usr/bin/caddy.plain /usr/bin/caddy \
    && addgroup -g 10001 datalab \
    && adduser -u 10001 -G datalab -H -D -s /sbin/nologin datalab \
    && mkdir -p /run/secrets/datalab /data /config \
    && chown datalab:datalab /run/secrets/datalab /data /config \
    && chmod 0700 /run/secrets/datalab
COPY images/gateway/Caddyfile /etc/datalab/Caddyfile
COPY images/gateway/problems.caddy /etc/datalab/problems.caddy
COPY images/gateway/entrypoint.sh /usr/local/bin/datalab-gateway
COPY --from=web /src/apps/web/dist /srv/web
ENV XDG_DATA_HOME=/data XDG_CONFIG_HOME=/config
USER 10001:10001
EXPOSE 8443 8080
HEALTHCHECK --interval=5s --timeout=3s --start-period=10s --retries=5 \
    CMD ["wget", "-q", "-O", "/dev/null", "http://127.0.0.1:8081/healthz"]
ENTRYPOINT ["/usr/local/bin/datalab-gateway"]
