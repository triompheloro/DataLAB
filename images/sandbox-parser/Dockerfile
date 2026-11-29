# SPDX-License-Identifier: AGPL-3.0-or-later
# The minimal sandbox image for parsing uploaded files (T-SBX-08): the interpreter alone, without
# the package installer. The parsers come with WP-M2-03. Non-root, read-only (NFR-SEC-032).

FROM python:3.14-slim-trixie@sha256:9aaa474097d094040649f2162a627c0049b408f52138d980916788d80f04802f
RUN groupadd --gid 10001 sandbox \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin sandbox \
    && python -m pip uninstall --yes pip
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10001:10001
WORKDIR /scratch
CMD ["python", "-I", "-c", "raise SystemExit(0)"]
