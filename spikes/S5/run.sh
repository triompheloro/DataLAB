#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Spike S5 (WP-S5): the code-to-form round trip, from a clean checkout. Needs uv. One command.
# Seeds are fixed (parameter sets and mutants are seeded by step type); about a minute.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p results
[ -d .venv ] || uv venv .venv -q
uv pip install -q -r requirements.txt --python .venv/bin/python
.venv/bin/python build_corpus.py --check     # the committed corpus/*.jsonl are what corpus_src builds
status=0
nice -n 19 .venv/bin/python -m pytest -q --junitxml=results/junit.xml > results/pytest.txt || status=$?
tail -3 results/pytest.txt
nice -n 19 .venv/bin/python evaluate.py results > /dev/null
nice -n 19 .venv/bin/python fuzz.py results/fuzz.jsonl > results/fuzz.txt
cat results/counts.txt results/fuzz.txt
exit "$status"
