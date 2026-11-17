# SPDX-License-Identifier: AGPL-3.0-or-later
import pytest
from datalab_common.sql import quote_identifier

pytestmark = pytest.mark.req("NFR-SEC-008")


@pytest.mark.parametrize(
    ("name", "quoted"),
    [("users", '"users"'), ('we"ird', '"we""ird"'), ("Mixed Case", '"Mixed Case"')],
)
def test_identifiers_are_quoted_with_inner_quotes_doubled(name: str, quoted: str) -> None:
    assert quote_identifier(name) == quoted


@pytest.mark.parametrize("name", ["", "a" * 64, "nul\x00byte", "line\nbreak"])
def test_identifiers_that_cannot_be_quoted_safely_are_refused(name: str) -> None:
    with pytest.raises(ValueError, match="identifier"):
        quote_identifier(name)
