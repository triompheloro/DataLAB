# SPDX-License-Identifier: AGPL-3.0-or-later
"""Collections and concurrency of the API conventions ("Collections", "Concurrency"; #57).

- A page is `{"items": […], "next_cursor": "…"}`; `next_cursor` is absent on the last page.
  `limit` is 1 to 500, 50 by default. The cursor is opaque to clients: the base64url form of the
  last item's sort key.
- A metadata resource carries `etag`, `W/"<version>"`, also sent as the `ETag` header.
"""

import base64
import binascii
import uuid
from typing import Annotated, Final

from datalab_common.errors import FieldProblem, MalformedRequestError
from fastapi import Query

DEFAULT_LIMIT: Final = 50
MAX_LIMIT: Final = 500

Limit = Annotated[int, Query(ge=1, le=MAX_LIMIT)]
Cursor = Annotated[str | None, Query(max_length=64)]


def encode_cursor(after: uuid.UUID) -> str:
    return base64.urlsafe_b64encode(after.bytes).decode().rstrip("=")


def decode_cursor(cursor: str | None) -> uuid.UUID | None:
    """The id after which the page starts; a cursor this server did not give is a 400."""
    if cursor is None:
        return None
    try:
        raw = base64.b64decode(cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True)
        return uuid.UUID(bytes=raw)
    except ValueError, binascii.Error:
        raise MalformedRequestError(
            problems=(FieldProblem("/cursor", "invalid_value", "invalid_value"),)
        ) from None


def etag(version: int) -> str:
    return f'W/"{version}"'
