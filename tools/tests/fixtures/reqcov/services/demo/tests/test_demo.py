# SPDX-License-Identifier: AGPL-3.0-or-later
import pytest


@pytest.mark.req("FR-DEMO-001")
def test_passes() -> None:
    pass


class TestGrouped:
    @pytest.mark.req("FR-DEMO-006")
    def test_inside_a_class(self) -> None:
        pass
