# SPDX-License-Identifier: AGPL-3.0-or-later
import json
from pathlib import Path

import audit_deps
import pytest

FIXTURE = Path(__file__).parent / "fixtures" / "audit" / "high-with-fix.json"


@pytest.mark.req("NFR-SEC-030")
def test_high_vulnerability_with_a_fix_blocks_and_moderate_only_warns() -> None:
    blocking, others = audit_deps.findings(json.loads(FIXTURE.read_text(encoding="utf-8")))
    assert blocking == ["uv.lock: requests 2.0.0: GHSA-high (high, fix available)"]
    assert others == ["uv.lock: minimatch 10.2.6: GHSA-moderate (moderate, fix available)"]


@pytest.mark.req("NFR-SEC-030")
def test_high_vulnerability_without_a_fix_does_not_block() -> None:
    report = json.loads(FIXTURE.read_text(encoding="utf-8"))
    del report["results"][0]["packages"][1]
    report["results"][0]["packages"][0]["vulnerabilities"][0]["affected"] = []
    blocking, others = audit_deps.findings(report)
    assert blocking == []
    assert others == ["uv.lock: requests 2.0.0: GHSA-high (high, no fix yet)"]


@pytest.mark.req("NFR-SEC-030")
def test_the_command_fails_on_the_fixture_report() -> None:
    assert audit_deps.main(["audit_deps.py", "--report", str(FIXTURE)]) == 1
