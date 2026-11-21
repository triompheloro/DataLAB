# SPDX-License-Identifier: AGPL-3.0-or-later
"""PostgreSQL row-level security on the workspace tables (WP-M1-11 part 2; data-model.md,
"Conventions for the schema"; #49, decisions 12 and 13).

The services' role sees and writes only rows of the workspaces its transaction is scoped to; with
no scope it sees none. It is the second line behind the decision function.
"""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Final

import pytest
from datalab_api.audit.schemas import Auth
from datalab_api.authz import service as authz
from datalab_api.db import migrate, tables
from datalab_common.testing_postgres import ScratchDatabase
from sqlalchemy import Table, func, insert, select, text, update
from sqlalchemy.exc import DBAPIError

pytestmark = pytest.mark.anyio

COVERED: Final = ("folder", "object", "permission", "workspace_permission", "secret")


@dataclass
class Two:
    database: ScratchDatabase
    mine: uuid.UUID
    theirs: uuid.UUID
    user_id: uuid.UUID
    grantee_id: uuid.UUID


@pytest.fixture
async def two(database: ScratchDatabase) -> AsyncIterator[Two]:
    """Two workspaces with a folder, an object, a grant, a capability and a secret each; a user
    of the first, and a grantee in the second only."""
    await migrate.upgrade(database.engine)
    mine, theirs, user_id, grantee_id = (uuid.uuid7() for _ in range(4))
    async with database.transaction() as connection:  # the owner: no policy applies
        for name, user in (("user", user_id), ("grantee", grantee_id)):
            await connection.execute(
                insert(tables.user).values(
                    id=user,
                    email=f"{name}@example.org",
                    display_name=name,
                    subject=name,
                    origin="federated",
                )
            )
        for workspace in (mine, theirs):
            folder_id, object_id = uuid.uuid7(), uuid.uuid7()
            await connection.execute(insert(tables.workspace).values(id=workspace, name="w"))
            await connection.execute(
                insert(tables.folder).values(id=folder_id, workspace_id=workspace, name="f")
            )
            await connection.execute(
                insert(tables.object_).values(
                    id=object_id,
                    workspace_id=workspace,
                    type="dashboard",
                    name="o",
                    owner_id=user_id,
                )
            )
            await connection.execute(
                insert(tables.permission).values(
                    id=uuid.uuid7(),
                    workspace_id=workspace,
                    target_id=object_id,
                    target_type="object",
                    principal_id=grantee_id,
                    principal_type="user",
                    level="view",
                )
            )
            await connection.execute(
                insert(tables.workspace_permission).values(
                    id=uuid.uuid7(),
                    workspace_id=workspace,
                    principal_type="role",
                    role="viewer",
                    capability="data.export",
                    allowed=True,
                )
            )
            await connection.execute(
                insert(tables.secret).values(
                    id=uuid.uuid7(), workspace_id=workspace, name="s", value_enc=b"x"
                )
            )
        await connection.execute(
            insert(tables.workspace_member).values(
                workspace_id=mine, principal_id=user_id, principal_type="user", role="editor"
            )
        )
        # The object in the other workspace belongs to the grantee, who is not a member there.
        await connection.execute(
            update(tables.object_)
            .where(tables.object_.c.workspace_id == theirs)
            .values(owner_id=grantee_id)
        )
    yield Two(database, mine, theirs, user_id, grantee_id)


def table(name: str) -> Table:
    return tables.metadata.tables[name]


async def workspaces_seen(
    two: Two, name: str, context: authz.SecurityContext | None
) -> set[uuid.UUID]:
    async with two.database.runtime().transaction() as connection:
        if context is not None:
            await authz.scope(connection, context)
        found = table(name)
        return set((await connection.execute(select(found.c.workspace_id))).scalars())


async def user_context(two: Two, user_id: uuid.UUID, **token: object) -> authz.SecurityContext:
    async with two.database.runtime().transaction() as connection:
        found = await authz.context_for(
            connection,
            user_id=user_id,
            auth=Auth.api_token(uuid.uuid7()) if token else Auth.session(),
            token_scopes=frozenset({"read"}) if token else None,
            token_workspace_id=token.get("workspace_id"),  # type: ignore[arg-type]
        )
        # context_for leaves no workspace open behind it.
        assert (
            await connection.execute(select(func.count()).select_from(tables.object_))
        ).scalar() == 0
    assert found is not None
    return found


@pytest.mark.req("NFR-SEC-004")
@pytest.mark.parametrize("name", COVERED)
async def test_without_a_scope_the_services_role_sees_no_row(two: Two, name: str) -> None:
    assert await workspaces_seen(two, name, None) == set()


@pytest.mark.req("NFR-SEC-004")
@pytest.mark.parametrize("name", COVERED)
async def test_a_scoped_transaction_sees_only_its_workspaces(two: Two, name: str) -> None:
    member = await user_context(two, two.user_id)
    assert await workspaces_seen(two, name, member) == {two.mine}


async def test_a_grant_brings_its_workspace_into_scope(two: Two) -> None:
    """A grantee who is not a member still reaches the workspace of the grant."""
    grantee = await user_context(two, two.grantee_id)
    assert await workspaces_seen(two, "object", grantee) == {two.mine, two.theirs}


@pytest.mark.req("FR-WS-030")
async def test_an_owner_reaches_the_workspace_of_their_object(two: Two) -> None:
    """Ownership gives `manage` (authorization.md, "Rules"), with no role and no grant."""
    async with two.database.transaction() as connection:  # the owner of the schema
        object_id = uuid.uuid7()
        await connection.execute(
            insert(tables.object_).values(
                id=object_id,
                workspace_id=two.theirs,
                type="dashboard",
                name="mine",
                owner_id=two.user_id,
            )
        )
    owner = await user_context(two, two.user_id)
    assert owner.workspaces == {two.mine, two.theirs}
    async with two.database.runtime().transaction() as connection:
        decision = await authz.decide(
            connection, owner, authz.Action("manage"), authz.Target.object(object_id)
        )
        listed = set(
            (
                await connection.execute(
                    select(tables.object_.c.id).where(
                        authz.visible(owner, "manage"), tables.object_.c.workspace_id == two.theirs
                    )
                )
            ).scalars()
        )
    assert decision.allowed
    assert listed == {object_id}


async def test_a_bound_token_narrows_the_scope_to_its_workspace(two: Two) -> None:
    bound = await user_context(two, two.grantee_id, workspace_id=two.theirs)
    assert await workspaces_seen(two, "object", bound) == {two.theirs}


@pytest.mark.req("NFR-SEC-004")
async def test_a_write_outside_the_scope_is_refused(two: Two) -> None:
    member = await user_context(two, two.user_id)
    with pytest.raises(DBAPIError, match="row-level security"):
        async with two.database.runtime().transaction() as connection:
            await authz.scope(connection, member)
            await connection.execute(
                insert(tables.folder).values(id=uuid.uuid7(), workspace_id=two.theirs, name="x")
            )


async def test_the_scope_ends_with_its_transaction(two: Two) -> None:
    member = await user_context(two, two.user_id)
    runtime = two.database.runtime()
    async with runtime.transaction() as connection:
        await authz.scope(connection, member)
    async with runtime.transaction() as connection:
        found = await connection.execute(select(tables.object_.c.id))
        assert found.all() == []


async def test_the_services_role_cannot_turn_the_policies_off(two: Two) -> None:
    with pytest.raises(DBAPIError):
        async with two.database.runtime().transaction() as connection:
            await connection.execute(text("ALTER TABLE object DISABLE ROW LEVEL SECURITY"))
