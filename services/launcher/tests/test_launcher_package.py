# SPDX-License-Identifier: AGPL-3.0-or-later
from importlib.metadata import metadata

import pytest


@pytest.mark.req("NFR-MNT-004")
def test_launcher_distribution_declares_the_project_licence() -> None:
    assert metadata("datalab-launcher")["License-Expression"] == "AGPL-3.0-or-later"
