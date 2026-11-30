#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Spike S3 (WP-S3): the reference suite and its measures, from a clean checkout. Needs uv.
# One command; about three minutes (the security run executes the 200 cases under 7 scenarios).
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p results
[ -d .venv ] || uv venv .venv -q
uv pip install -q -r requirements.txt --python .venv/bin/python
.venv/bin/python make_model.py          # rewrites model/ (the files are committed; no change expected)
.venv/bin/python build_reference.py --check
status=0
nice -n 19 .venv/bin/python -m pytest -q -p no:cacheprovider --junitxml=results/junit.xml > results/pytest.txt || status=$?
tail -5 results/pytest.txt
nice -n 19 .venv/bin/python measure.py
echo "reference suite: results/pytest.txt; generated query cost: results/complexity.jsonl"
exit "$status"  # the suite holds known failures (see docs/02-architecture/spikes/S3.md): non-zero is expected
