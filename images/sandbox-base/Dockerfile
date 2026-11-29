# SPDX-License-Identifier: AGPL-3.0-or-later
# The base sandbox image (sandbox.md, "Sandbox kinds"): enough Python for a trivial task and the
# agent skeleton. The data science environment is WP-M5-01. Non-root, run with a read-only root
# file system by the launcher (NFR-SEC-032); it holds no secret and no compiler.

FROM python:3.14-slim-trixie@sha256:9aaa474097d094040649f2162a627c0049b408f52138d980916788d80f04802f
RUN groupadd --gid 10001 sandbox \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin sandbox
COPY images/sandbox-agent/agent.py /opt/datalab/agent.py
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10001:10001
WORKDIR /scratch
# CMD, not ENTRYPOINT: the launcher's template never sets a command, the image's task runs.
CMD ["python", "-I", "/opt/datalab/agent.py"]
