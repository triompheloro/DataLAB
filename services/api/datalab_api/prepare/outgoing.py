# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where a connection may go: the outgoing guard for the `data_source` purpose (NFR-SEC-022,
T-SRC-02; application-security.md, "Outgoing connections").

The allow-list is the operator's (`DL_EGRESS_ALLOW`) and the platform administrators' (the platform
setting `egress.allow`, written by `PUT /admin/network`). Every connection of a source goes through
`checked`, which resolves the name once and refuses what is not allowed; the connector then
connects to the address it returns and to no other. `app.state.egress_guard` lets a test supply a
guard with its own resolver and networks; the application sets none.
"""

from collections.abc import Callable
from typing import Any, Final

from datalab_common import egress
from fastapi import Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.db.tables import platform_setting

SETTING: Final = "egress.allow"
Factory = Callable[[egress.AllowList], egress.Guard]


async def allow_list(connection: AsyncConnection, request: Request) -> egress.AllowList:
    """The operator's entries and the administrators'."""
    value = (
        await connection.execute(
            select(platform_setting.c.value).where(platform_setting.c.name == SETTING)
        )
    ).scalar()
    stored: list[Any] = [] if value is None else list(value["entries"])
    operator: tuple[egress.Destination, ...] = request.app.state.egress_operator
    return egress.merged(
        operator,
        (egress.Destination(i["purpose"], i["host"], frozenset(i["ports"])) for i in stored),
    )


def guard(request: Request, allowed: egress.AllowList) -> egress.Guard:
    factory: Factory | None = getattr(request.app.state, "egress_guard", None)
    return factory(allowed) if factory is not None else egress.Guard(allowed)


async def checked(guard_: egress.Guard, host: str, port: int) -> egress.Checked:
    """The address a connection to `host` may be made to, or `egress.RefusedError`."""
    return await guard_.check("data_source", host, port)
