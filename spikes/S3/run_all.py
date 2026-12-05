# SPDX-License-Identifier: AGPL-3.0-or-later
"""Developer helper: run every case and print the failures."""

import sys

from allcases import ALL
from compiler import Security
from engine import connect
from oracle import load_model
from rls import SCENARIOS
from runner import run

model = load_model()
con = connect()
bad = 0
for case in ALL:
    sec = SCENARIOS[case.rls].security if case.rls else Security()
    data = SCENARIOS[case.rls].secure(model) if case.rls else model
    out = run(case, con, sec, case.expected(data))
    if out.status != "pass":
        bad += 1
        print(case.id, case.expr[:70], "->", out.reason[:200])
print(f"{len(ALL) - bad} passed, {bad} failed of {len(ALL)}", file=sys.stderr)
