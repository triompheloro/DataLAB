# SPDX-License-Identifier: AGPL-3.0-or-later
# The API service (deployment.md, "Topology"). Also runs the one-shot `migrate` service.
# Non-root, read-only root file system (NFR-SEC-032): nothing is written outside /tmp.

FROM ghcr.io/astral-sh/uv:0.13.8@sha256:5cc1805e2426484abca4ad46ea783bab281fdb225fd82d8ce6d66a81254bac85 AS uv

FROM python:3.14-slim-trixie@sha256:9aaa474097d094040649f2162a627c0049b408f52138d980916788d80f04802f AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /src
COPY pyproject.toml uv.lock ./
COPY services services
COPY packages/client-python packages/client-python
RUN uv sync --frozen --no-dev --no-editable --package datalab-api --python /usr/local/bin/python3 \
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
