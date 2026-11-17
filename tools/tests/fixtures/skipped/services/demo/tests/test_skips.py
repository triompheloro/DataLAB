# SPDX-License-Identifier: AGPL-3.0-or-later
import pytest


@pytest.mark.skip(reason="flaky")
def test_without_issue() -> None:
    pass


@pytest.mark.skip(reason="waits for the connector, #42")
def test_with_issue() -> None:
    pass
