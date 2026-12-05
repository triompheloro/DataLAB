# SPDX-License-Identifier: AGPL-3.0-or-later
# The minimal sandbox image for parsing uploaded files (T-SBX-08, NFR-SEC-009): the interpreter, the
# four libraries the parsers use (pinned by hash, no compiler, no package installer) and the parser
# itself. It holds no credential and no client library, and runs with no network. Non-root,
# read-only (NFR-SEC-032). The raw file is mounted read-only at /input; the Parquet file and the
# report are written to /output.

FROM python:3.14-slim-trixie@sha256:9aaa474097d094040649f2162a627c0049b408f52138d980916788d80f04802f AS libraries
COPY images/sandbox-parser/requirements.txt /tmp/requirements.txt
RUN python -m pip install --no-cache-dir --require-hashes --only-binary=:all: \
    --target /libraries -r /tmp/requirements.txt

FROM python:3.14-slim-trixie@sha256:9aaa474097d094040649f2162a627c0049b408f52138d980916788d80f04802f
RUN groupadd --gid 10001 sandbox \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin sandbox \
    && python -m pip uninstall --yes pip
# In the interpreter's own packages: `python -I` ignores the environment's search path.
COPY --from=libraries /libraries /usr/local/lib/python3.14/site-packages
COPY images/sandbox-parser/datalab_parser /usr/local/lib/python3.14/site-packages/datalab_parser
RUN python -m compileall -q /usr/local/lib/python3.14/site-packages
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10001:10001
WORKDIR /scratch
CMD ["python", "-I", "-m", "datalab_parser"]
