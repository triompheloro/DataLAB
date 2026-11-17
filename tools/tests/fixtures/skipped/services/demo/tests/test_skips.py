# SPDX-License-Identifier: AGPL-3.0-or-later
import unittest

import pytest


@pytest.mark.skip(reason="flaky")
def test_without_issue() -> None:
    pass


@pytest.mark.skip(reason="waits for the connector, #42")
def test_with_issue() -> None:
    pass


def test_imports_or_skips() -> None:
    pytest.importorskip("polars")


@unittest.skip("not ready")
def test_unittest_skip() -> None:
    pass
