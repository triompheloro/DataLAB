# SPDX-License-Identifier: AGPL-3.0-or-later
# The sandbox launcher (deployment.md, "Topology"). Non-root, read-only root file system
# (NFR-SEC-032). The container runtime's socket is mounted by the Compose file, for this service
# only; the user reaches it through the group the Compose file adds.

FROM ghcr.io/astral-sh/uv:0.13.8@sha256:5cc1805e2426484abca4ad46ea783bab281fdb225fd82d8ce6d66a81254bac85 AS uv

FROM python:3.14-slim-trixie@sha256:9aaa474097d094040649f2162a627c0049b408f52138d980916788d80f04802f AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /src
COPY pyproject.toml uv.lock ./
COPY services services
COPY packages/client-python packages/client-python
# A member of the uv workspace; only the launcher and what it needs are installed.
COPY crates/dl-py/pyproject.toml crates/dl-py/pyproject.toml
RUN uv sync --frozen --no-dev --no-editable --package datalab-launcher --python /usr/local/bin/python3 \
    && rm -rf /root/.cache

FROM python:3.14-slim-trixie@sha256:9aaa474097d094040649f2162a627c0049b408f52138d980916788d80f04802f
RUN groupadd --gid 10001 datalab \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin datalab \
    && mkdir -p /run/secrets/datalab \
    && chown datalab:datalab /run/secrets/datalab \
    && chmod 0700 /run/secrets/datalab
COPY --from=build /src/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10001:10001
EXPOSE 8000 9100
HEALTHCHECK --interval=10s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-m", "datalab_launcher.healthcheck"]
CMD ["python", "-m", "datalab_launcher"]
