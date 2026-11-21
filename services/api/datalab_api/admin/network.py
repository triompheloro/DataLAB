# SPDX-License-Identifier: AGPL-3.0-or-later
"""Allowed outgoing destinations (resources.md, "Platform administration", `/admin/network`;
NFR-SEC-022; #70, decision 11).

The list is the operator's entries of `DL_EGRESS_ALLOW`, read-only, and the entries platform
administrators keep here, stored as the platform setting `egress.allow` with its version (the
ETag). `PUT` replaces the administrators' entries; every change is audited as
`egress.allow_list_changed` with the number of entries and the purposes and hosts added and
removed, never the ports.
"""

from typing import Annotated, Any, Final

from datalab_common import egress
from datalab_common.errors import PreconditionFailedError
from fastapi import APIRouter, Header, Request, Response
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.admin import schemas
from datalab_api.admin.users import PLATFORM, Admin, AdminCaller, _entry, _platform_only
from datalab_api.audit import service as audit
from datalab_api.auth import service as auth
from datalab_api.catalogue import service as catalogue
from datalab_api.db.tables import platform_setting

router = APIRouter(prefix="/api/v1/admin/network", tags=["platform administration"])
SETTING: Final = "egress.allow"
IfMatch = Annotated[str | None, Header(max_length=64)]


def etag(version: int) -> str:
    return f'W/"{version}"'


async def _stored(connection: AsyncConnection, *, lock: bool = False) -> tuple[int, list[Any]]:
    query = select(platform_setting.c.value).where(platform_setting.c.name == SETTING)
    value = (await connection.execute(query.with_for_update() if lock else query)).scalar()
    if value is None:
        return 0, []
    return int(value["version"]), list(value["entries"])


def _destination(item: dict[str, Any]) -> egress.Destination:
    return egress.Destination(item["purpose"], item["host"], frozenset(item["ports"]))


def _names(entries: list[Any]) -> set[str]:
    """`purpose:host` of each entry, as audit details allow: a range's `/` is written `_`."""
    return {f"{item['purpose']}:{item['host'].replace('/', '_')}" for item in entries}


# Audit details hold at most 50 items per list, each a short name that cannot be read as a
# secret; a name the audit rules refuse (a long or hexadecimal host) is counted in
# `omitted_count` instead, so that the change is always audited (#70, decision 11).
AUDITED: Final = 50


def _audited(names: set[str]) -> tuple[list[str], int]:
    kept = sorted(name for name in names if audit.is_detail_value(name))[:AUDITED]
    return kept, len(names) - len(kept)


def operator_entries(request: Request) -> tuple[egress.Destination, ...]:
    found: tuple[egress.Destination, ...] = request.app.state.egress_operator
    return found


async def allow_list(connection: AsyncConnection, request: Request) -> egress.AllowList:
    """The whole allow-list: the operator's entries and the administrators'."""
    _, stored = await _stored(connection)
    return egress.merged(operator_entries(request), (_destination(item) for item in stored))


def _answer(request: Request, version: int, stored: list[Any]) -> schemas.NetworkDestinations:
    operator = [
        schemas.NetworkDestinationOut(
            purpose=entry.purpose, host=entry.host, ports=sorted(entry.ports), source="operator"
        )
        for entry in operator_entries(request)
    ]
    administrator = [
        schemas.NetworkDestinationOut(
            purpose=item["purpose"],
            host=item["host"],
            ports=sorted(item["ports"]),
            source="administrator",
        )
        for item in stored
    ]
    return schemas.NetworkDestinations(items=operator + administrator, etag=etag(version))


@router.get("", openapi_extra=PLATFORM)
async def read_network(
    context: auth.Context, who: Admin, request: Request, response: Response
) -> schemas.NetworkDestinations:
    """The allowed outgoing destinations (NFR-SEC-022)."""
    _platform_only(who)
    async with context.database.transaction() as connection:
        version, stored = await _stored(connection)
    response.headers["ETag"] = etag(version)
    return _answer(request, version, stored)


@router.put("", openapi_extra=PLATFORM)
async def replace_network(
    context: auth.Context,
    who: Admin,
    caller: AdminCaller,
    request: Request,
    response: Response,
    wanted: schemas.NetworkRequest,
    if_match: IfMatch = None,
) -> schemas.NetworkDestinations:
    """Replace the administrators' destinations; the operator's stay (NFR-SEC-022)."""
    async with (
        catalogue.refusals_audited(context, who, "egress.allow_list_changed", None, caller.address),
        context.database.transaction() as connection,
    ):
        _platform_only(who)
        version, before = await _stored(connection, lock=True)
        if if_match is not None and if_match != etag(version):
            raise PreconditionFailedError(headers={"ETag": etag(version)})
        entries = [
            {"purpose": item.purpose, "host": egress.normal(item.host), "ports": sorted(item.ports)}
            for item in wanted.items
        ]
        value = {"version": version + 1, "entries": entries}
        await connection.execute(
            insert(platform_setting)
            .values(name=SETTING, value=value, updated_at=context.clock.now())
            .on_conflict_do_update(
                index_elements=["name"], set_={"value": value, "updated_at": context.clock.now()}
            )
        )
        added, added_omitted = _audited(_names(entries) - _names(before))
        removed, removed_omitted = _audited(_names(before) - _names(entries))
        await audit.record(
            connection,
            _entry(
                who,
                caller,
                "egress.allow_list_changed",
                entry_count=len(entries),
                added=added,
                removed=removed,
                omitted_count=added_omitted + removed_omitted,
            ),
            clock=context.clock,
        )
    response.headers["ETag"] = etag(version + 1)
    return _answer(request, version + 1, entries)
