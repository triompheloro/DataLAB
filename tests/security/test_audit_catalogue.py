# SPDX-License-Identifier: AGPL-3.0-or-later
"""The audit event catalogue is the one of audit.md, as data (WP-M1-10, FR-WS-050)."""

import re
from pathlib import Path

import pytest
from datalab_api.audit import catalogue

pytestmark = pytest.mark.req("FR-WS-050")

AUDIT = Path(__file__).resolve().parents[2] / "docs/04-security/audit.md"
NAME = re.compile(r"`([a-z_]+\.[a-z_]+)`")


def documented() -> set[str]:
    section = AUDIT.read_text(encoding="utf-8").split("## Event catalogue")[1].split("\n## ")[0]
    rows = [line for line in section.splitlines() if line.startswith("| ") and "`" in line]
    return {name for row in rows for name in NAME.findall(row.split("|")[2])}


def test_every_event_of_audit_md_is_registered_and_no_other() -> None:
    names = documented()
    assert len(names) > 90
    assert set(catalogue.EVENTS) == names | {"object.opened"}


def test_every_detail_field_is_an_identifier_name() -> None:
    for name, fields in catalogue.EVENTS.items():
        for field in fields:
            assert re.fullmatch(r"[a-z][a-z0-9_]*", field), (name, field)
