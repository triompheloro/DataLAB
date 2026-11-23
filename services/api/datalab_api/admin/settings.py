# SPDX-License-Identifier: AGPL-3.0-or-later
"""Platform settings (resources.md, "Platform administration", `/admin/settings`; FR-WS-022;
WP-M1-32, #126).

The one setting so far is `workspace_creation`, stored as the platform setting of that name and
read by `POST /workspaces` and `GET /me` through the same rule (`auth.may_create_workspaces`).
The settings' version, their ETag, is the platform setting `settings.version`; every change
increments it. A change writes `settings.changed` with the setting's name, never its value
(audit.md); a `PATCH` that changes nothing writes nothing.
"""

from typing import Annotated, Final

from datalab_common.errors import PreconditionFailedError
from fastapi import APIRouter, Header, Response
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.admin import schemas
from datalab_api.admin.users import PLATFORM, Admin, AdminCaller, _entry, _platform_only
from datalab_api.audit import service as audit
from datalab_api.auth import service as auth
from datalab_api.catalogue import service as catalogue
from datalab_api.db.tables import platform_setting

router = APIRouter(prefix="/api/v1/admin/settings", tags=["platform administration"])
VERSION: Final = "settings.version"
IfMatch = Annotated[str | None, Header(max_length=64)]


def etag(version: int) -> str:
    return f'W/"{version}"'


async def _version(connection: AsyncConnection, *, lock: bool = False) -> int:
    query = select(platform_setting.c.value).where(platform_setting.c.name == VERSION)
    found = (await connection.execute(query.with_for_update() if lock else query)).scalar()
    return found if isinstance(found, int) else 0


async def _answer(connection: AsyncConnection, version: int) -> schemas.PlatformSettings:
    return schemas.PlatformSettings(
        workspace_creation=await auth.workspace_creation(connection), etag=etag(version)
    )


@router.get("", openapi_extra=PLATFORM)
async def read_settings(
    context: auth.Context, who: Admin, response: Response
) -> schemas.PlatformSettings:
    """The platform settings (FR-WS-022)."""
    _platform_only(who)
    async with context.database.transaction() as connection:
        found = await _answer(connection, await _version(connection))
    response.headers["ETag"] = found.etag
    return found


@router.patch("", openapi_extra=PLATFORM)
async def change_settings(
    context: auth.Context,
    who: Admin,
    caller: AdminCaller,
    response: Response,
    change: schemas.PlatformSettingsChange,
    if_match: IfMatch = None,
) -> schemas.PlatformSettings:
    """Change the settings given; null returns one to its default (FR-WS-022)."""
    given = change.model_dump(exclude_unset=True)
    async with (
        catalogue.refusals_audited(context, who, "settings.changed", None, caller.address),
        context.database.transaction() as connection,
    ):
        _platform_only(who)
        version = await _version(connection, lock=True)
        if if_match is not None and if_match != etag(version):
            raise PreconditionFailedError(headers={"ETag": etag(version)})
        now = context.clock.now()
        if "workspace_creation" in given:
            # Null returns to the default; the service may not delete settings, so the default
            # is written.
            wanted = given["workspace_creation"] or auth.CREATION_DEFAULT
            await connection.execute(
                insert(platform_setting)
                .values(name=auth.CREATION_SETTING, value=wanted, updated_at=now)
                .on_conflict_do_update(
                    index_elements=["name"], set_={"value": wanted, "updated_at": now}
                )
            )
            version += 1
            await connection.execute(
                insert(platform_setting)
                .values(name=VERSION, value=version, updated_at=now)
                .on_conflict_do_update(
                    index_elements=["name"], set_={"value": version, "updated_at": now}
                )
            )
            await audit.record(
                connection,
                _entry(who, caller, "settings.changed", setting=auth.CREATION_SETTING),
                clock=context.clock,
            )
        found = await _answer(connection, version)
    response.headers["ETag"] = found.etag
    return found
