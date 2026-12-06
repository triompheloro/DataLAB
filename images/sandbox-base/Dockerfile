# SPDX-License-Identifier: AGPL-3.0-or-later
# The base sandbox image (sandbox.md, "Sandbox kinds"): enough Python for a task, the agent
# skeleton and what a Python step of a recipe needs to read and write a dataframe (pandas and
# Arrow, pinned by hash, no compiler and no package installer). The data science environment is
# WP-M5-01. Non-root, run with a read-only root file system by the launcher (NFR-SEC-032); it
# holds no secret.

FROM python:3.14-slim-trixie@sha256:9aaa474097d094040649f2162a627c0049b408f52138d980916788d80f04802f AS libraries
COPY images/sandbox-base/requirements.txt /tmp/requirements.txt
RUN python -m pip install --no-cache-dir --require-hashes --only-binary=:all: \
    --target /libraries -r /tmp/requirements.txt

FROM python:3.14-slim-trixie@sha256:9aaa474097d094040649f2162a627c0049b408f52138d980916788d80f04802f
RUN groupadd --gid 10001 sandbox \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin sandbox \
    && python -m pip uninstall --yes pip
COPY --from=libraries /libraries /usr/local/lib/python3.14/site-packages
COPY images/sandbox-agent/agent.py images/sandbox-agent/step_runner.py /opt/datalab/
RUN python -m compileall -q /usr/local/lib/python3.14/site-packages
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10001:10001
WORKDIR /scratch
# CMD, not ENTRYPOINT: the launcher's template never sets a command, the image's task runs (the
# Python step runner when the template selects it with DL_TASK=code_step).
CMD ["python", "-I", "/opt/datalab/agent.py"]
