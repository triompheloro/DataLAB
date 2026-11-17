# SPDX-License-Identifier: AGPL-3.0-or-later
import pytest


@pytest.mark.req("FR-NOPE-001")
def test_cites_an_unknown_requirement() -> None:
    pass
