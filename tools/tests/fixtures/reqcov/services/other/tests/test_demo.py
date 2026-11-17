# SPDX-License-Identifier: AGPL-3.0-or-later
# Same file and function names as services/demo/tests/test_demo.py, another requirement.
import pytest


@pytest.mark.req("FR-DEMO-007")
def test_passes() -> None:
    pass
