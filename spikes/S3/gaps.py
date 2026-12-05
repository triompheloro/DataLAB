# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which specification gaps each reference case depends on (S3.md, "Specification gaps").

A case depends on a gap when its expected result would change under another reading of the
specification. A case may depend on several. Inline `gap=` arguments of the case files are merged
with this table; `test_reference.py` checks the rules below so that a new case cannot forget them.
"""

# Explicit dependences, found by reading every case against G1 to G19.
# fmt: off
EXPLICIT: dict[str, set[str]] = {
    "G1": {"D-003", "D-007", "D-018", "D-019", "D-036", "D-046"},
    # empty or 0 over no row: every case whose expected value is empty because a context is empty
    "G2": {
        "A-039",
        "D-017",
        "D-018",
        "D-019",
        "D-020",
        "D-042",
        "P-001",
        "P-002",
        "P-003",
        "P-004",
        "P-005",
        "P-010",
        "P-012",
        "P-013",
        "P-014",
        "P-015",
        "P-016",
        "P-017",
        "P-018",
        "P-019",
        "P-020",
        "P-033",
        "P-034",
        "S-004",
        "S-008",
        "S-013",
    },
    "G3": {"F-003", "F-004"},
    "G4": {"R-034", "R-041", "R-042"},
    "G5": {
        "P-006",
        "P-009",
        "P-011",
        "P-012",
        "P-013",
        "P-014",
        "P-015",
        "P-016",
        "P-017",
        "P-018",
        "P-019",
        "P-020",
        "P-021",
        "P-028",
        "P-033",
        "P-034",
        "P-035",
        "P-036",
        "P-037",
    },
    "G6": {"A-005", "A-033", "M-007", "D-007", "D-027"},  # plus the date rule below
    "G7": {"D-056"},
    "G8": {"R-063"},
    "G9": {"A-016", "A-017", "S-016"},
    "G10": {"D-015"},
    "G11": {"D-060"},
    "G12": {"R-079"},
    "G13": {"R-021"},
    "G14": {"P-029"},
    "G15": {"S-014"},
    "G16": {"A-005", "A-007", "A-033", "M-007", "D-007", "D-027", "S-006", "S-007", "S-010"},
    "G17": {"E-001"},
    "G18": set(),
    "G19": {"S-006", "S-007", "S-010"},
}


# fmt: on


def gaps_of(case_id: str, group_by: list[str], inline: str) -> list[str]:
    found = {g for g, ids in EXPLICIT.items() if case_id in ids}
    found |= {g for g in inline.split(",") if g}
    calendar = set(group_by)
    # Groups come from the fact rows: December 2024 has no sale, so a month, year-month or day
    # grouping lists fewer members than the date table has (G6).
    if (
        "Calendar.YearMonth" in calendar
        or "Calendar.Date" in calendar
        or {"Calendar.Year", "Calendar.Month"} <= calendar
    ):
        found.add("G6")
    return sorted(found, key=lambda g: int(g[1:]))
