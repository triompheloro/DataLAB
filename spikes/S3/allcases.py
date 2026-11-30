# SPDX-License-Identifier: AGPL-3.0-or-later
"""The reference suite: every case, in a fixed order."""

import cases_agg
import cases_period
import cases_rls
import cases_rows
from casebase import Case

ALL: list[Case] = [*cases_rows.CASES, *cases_agg.CASES, *cases_period.CASES, *cases_rls.CASES]
