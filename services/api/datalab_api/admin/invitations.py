# SPDX-License-Identifier: AGPL-3.0-or-later
"""Inviting a person to the bundled identity server (resources.md, `POST /users/invitations`;
FR-WS-020; #57, decision 15).

The account is created at the identity server with a temporary password, which the answer shows
once and which is replaced at first sign-in; it is never stored, logged or audited. The DataLab
user comes with it, active and with its personal workspace. If DataLab cannot record the user,
the identity server's account is removed again.
"""

import uuid
from typing import Any

from datalab_common import logs
from datalab_common.errors import ConflictError, ServiceUnavailableError
from fastapi import APIRouter, Request, Response
from sqlalchemy import func, insert, select

from datalab_api.admin import schemas
from datalab_api.admin.users import PLATFORM, Admin, AdminCaller, _entry, _person, _platform_only
from datalab_api.audit import service as audit
from datalab_api.audit.schemas import Actor, Entry
from datalab_api.auth import service as auth
from datalab_api.authz import service as authz
from datalab_api.catalogue import service as catalogue
from datalab_api.db.tables import user

router = APIRouter(prefix="/api/v1/users", tags=["users"])
log = logs.get_logger(__name__)


def _accounts(request: Request) -> auth.Accounts:
    if not getattr(request.app.state, "bundled_identity", False):
        # Another issuer creates its accounts at first sign-in.
        raise ConflictError()
    found: auth.Accounts | None = getattr(request.app.state, "accounts", None)
    if found is None:
        raise ServiceUnavailableError()
    return found


@router.post("/invitations", status_code=201, openapi_extra=PLATFORM)
async def invite(
    context: auth.Context,
    who: Admin,
    caller: AdminCaller,
    request: Request,
    wanted: schemas.InvitationRequest,
    response: Response,
) -> schemas.Invitation:
    """Invite a person: an account at the bundled identity server and its DataLab user."""
    password = auth.temporary_password()
    subject: str | None = None
    accounts: auth.Accounts | None = None
    try:
        async with (
            catalogue.refusals_audited(context, who, "user.invited", None, caller.address),
            context.database.transaction() as connection,
        ):
            _platform_only(who)
            accounts = _accounts(request)
            known = (
                await connection.execute(
                    select(user.c.id).where(func.lower(user.c.email) == wanted.email.lower())
                )
            ).first()
            if known is not None:
                raise ConflictError()
            try:
                subject = await accounts.create(wanted.email, wanted.display_name, password)
            except auth.AccountExistsError:
                raise ConflictError() from None
            except auth.AccountsUnavailableError as error:
                log.warning(
                    "identity.accounts_unavailable",
                    "The identity server's administration interface failed",
                    reason=str(error),
                )
                raise ServiceUnavailableError() from None
            user_id = uuid.uuid7()
            row: Any = (
                await connection.execute(
                    insert(user)
                    .values(
                        id=user_id,
                        email=wanted.email,
                        display_name=wanted.display_name,
                        subject=subject,
                        origin="local",
                    )
                    .returning(user)
                )
            ).one()
            workspace_id = await authz.create_personal_workspace(
                connection, user_id, wanted.display_name
            )
            await audit.record(
                connection,
                _entry(who, caller, "user.invited", user_id=user_id, origin="local"),
                clock=context.clock,
            )
            await audit.record(
                connection,
                Entry(
                    event="workspace.created",
                    actor=Actor.user(who.user_id),
                    auth=who.auth,
                    workspace_id=workspace_id,
                    object_type="workspace",
                    object_id=workspace_id,
                    details={"is_personal": True},
                    source_addr=caller.address,
                ),
                clock=context.clock,
            )
    except BaseException:
        if subject is not None and accounts is not None:
            try:
                await accounts.remove(subject)
            except auth.AccountsUnavailableError as error:
                log.error(
                    "identity.account_left",
                    "An invited account could not be removed from the identity server",
                    reason=str(error),
                )
        raise
    response.headers["Location"] = f"/api/v1/users/{user_id}"
    return schemas.Invitation(user=_person(row, []), temporary_password=password)
