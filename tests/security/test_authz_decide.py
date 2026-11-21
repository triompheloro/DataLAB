# SPDX-License-Identifier: AGPL-3.0-or-later
"""The authorisation core (WP-M1-11 part 1; authorization.md, "Decision algorithm"; #49).

Core area. The decision table is data: every persona against every target and level, with the
answer authorization.md gives. The listing filter must agree with the decision on every object,
and grants only ever add access.
"""

import dataclasses
import importlib.util
import random
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import pytest
from datalab_api.audit.schemas import Auth
from datalab_api.authz import decide as core
from datalab_api.authz import service as authz
from datalab_api.db import migrate, tables
from datalab_common.clock import ManualClock
from datalab_common.errors import NotFoundError, PermissionDeniedError
from datalab_common.testing_postgres import ScratchDatabase
from sqlalchemy import Executable, insert, select, update

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.req("FR-WS-030"),
    pytest.mark.req("FR-WS-031"),
    pytest.mark.req("FR-WS-032"),
]

NOW: Final = datetime(2026, 11, 21, 10, 0, tzinfo=UTC)
LEVELS: Final[tuple[authz.Level, ...]] = ("view", "edit", "manage")


@dataclass
class World:
    """Two workspaces, folders, objects, users and groups, by name."""

    database: ScratchDatabase
    ids: dict[str, uuid.UUID] = field(default_factory=dict)

    def __getitem__(self, name: str) -> uuid.UUID:
        return self.ids[name]

    async def run(self, statement: Executable) -> None:
        async with self.database.transaction() as connection:
            await connection.execute(statement)

    async def user(self, name: str, *, admin: bool = False) -> None:
        self.ids[name] = uuid.uuid7()
        await self.run(
            insert(tables.user).values(
                id=self[name],
                email=f"{name}@example.org",
                display_name=name,
                subject=name,
                origin="federated",
                is_platform_admin=admin,
            )
        )

    async def group(self, name: str, *members: str) -> None:
        self.ids[name] = uuid.uuid7()
        await self.run(insert(tables.group).values(id=self[name], name=name, origin="local"))
        for member in members:
            await self.run(
                insert(tables.group_member).values(group_id=self[name], user_id=self[member])
            )

    async def member(self, workspace: str, principal: str, role: str, kind: str = "user") -> None:
        await self.run(
            insert(tables.workspace_member).values(
                workspace_id=self[workspace],
                principal_id=self[principal],
                principal_type=kind,
                role=role,
            )
        )

    async def grant(
        self, target: str, principal: str, level: str, *, kind: str = "user"
    ) -> uuid.UUID:
        target_type = "folder" if target.startswith("folder") else "object"
        workspace = self.ids[f"{target}.workspace"]
        grant_id = uuid.uuid7()
        await self.run(
            insert(tables.permission).values(
                id=grant_id,
                workspace_id=workspace,
                target_id=self[target],
                target_type=target_type,
                principal_id=self[principal],
                principal_type=kind,
                level=level,
            )
        )
        return grant_id

    async def folder(self, name: str, workspace: str, parent: str | None = None) -> None:
        self.ids[name] = uuid.uuid7()
        self.ids[f"{name}.workspace"] = self[workspace]
        await self.run(
            insert(tables.folder).values(
                id=self[name],
                workspace_id=self[workspace],
                parent_id=self[parent] if parent else None,
                name=name,
            )
        )

    async def object(self, name: str, workspace: str, folder: str | None, owner: str) -> None:
        self.ids[name] = uuid.uuid7()
        self.ids[f"{name}.workspace"] = self[workspace]
        await self.run(
            insert(tables.object_).values(
                id=self[name],
                workspace_id=self[workspace],
                folder_id=self[folder] if folder else None,
                type="dashboard",
                name=name,
                owner_id=self[owner],
            )
        )


@pytest.fixture
async def world(database: ScratchDatabase) -> AsyncIterator[World]:
    await migrate.upgrade(database.engine)
    found = World(database)
    for name in ("shared", "other"):
        found.ids[name] = uuid.uuid7()
        await found.run(insert(tables.workspace).values(id=found[name], name=name))
    for name in (
        "wadmin",
        "editor",
        "viewer",
        "analyst",
        "grantee",
        "reviewer",
        "owner",
        "outsider",
        "promoted",
        "deactivated",
    ):
        await found.user(name)
    await found.user("platform", admin=True)
    await found.group("analysts", "analyst")
    await found.group("reviewers", "reviewer")
    await found.member("shared", "wadmin", "administrator")
    await found.member("shared", "editor", "editor")
    await found.member("shared", "viewer", "viewer")
    await found.member("shared", "analysts", "viewer", kind="group")
    await found.member("shared", "owner", "viewer")
    await found.member("shared", "promoted", "viewer")
    await found.member("shared", "deactivated", "editor")
    await found.member("other", "outsider", "editor")
    await found.folder("folder_top", "shared")
    await found.folder("folder_sub", "shared", "folder_top")
    await found.object("loose", "shared", None, "owner")
    await found.object("in_top", "shared", "folder_top", "editor")
    await found.object("in_sub", "shared", "folder_sub", "editor")
    await found.object("elsewhere", "other", None, "outsider")
    await found.object("deleted", "shared", "folder_top", "editor")
    await found.run(
        update(tables.object_).where(tables.object_.c.id == found["deleted"]).values(deleted_at=NOW)
    )
    # A grant on a folder reaches its content and its sub-folders.
    await found.grant("folder_top", "grantee", "edit")
    # A grant to a group reaches its members.
    await found.grant("in_sub", "reviewers", "view", kind="group")
    # A more specific grant never reduces: the editor keeps `edit` despite `view` here.
    await found.grant("in_top", "editor", "view")
    # A viewer with `manage` on a sub-folder.
    await found.grant("folder_sub", "promoted", "manage")
    await found.run(
        update(tables.user)
        .where(tables.user.c.id == found["deactivated"])
        .values(status="deactivated")
    )
    yield found


async def context(world: World, name: str, **token: Any) -> authz.SecurityContext | None:
    auth = Auth.api_token(uuid.uuid7()) if token else Auth.session()
    async with world.database.transaction() as connection:
        return await authz.context_for(
            connection,
            user_id=world[name],
            auth=auth,
            token_scopes=frozenset(token.get("scopes", ())) if token else None,
            token_workspace_id=token.get("workspace_id"),
        )


async def answer(
    world: World, who: authz.SecurityContext, level: authz.Level, target: str, **action: Any
) -> str:
    if target in ("shared", "other"):
        aimed = authz.Target.workspace(world[target])
    elif target.startswith("folder"):
        aimed = authz.Target.folder(world[target])
    else:
        aimed = authz.Target.object(world[target])
    async with world.database.transaction() as connection:
        decision = await authz.decide(connection, who, authz.Action(level, **action), aimed)
    return "allow" if decision.allowed else str(decision.reason)


ALLOW, FORBIDDEN, NOT_FOUND = "allow", "forbidden", "not_found"

# persona -> target -> the answer for view, edit, manage.
TABLE: Final[dict[str, dict[str, tuple[str, str, str]]]] = {
    "wadmin": {
        "loose": (ALLOW, ALLOW, ALLOW),
        "in_top": (ALLOW, ALLOW, ALLOW),
        "in_sub": (ALLOW, ALLOW, ALLOW),
        "folder_top": (ALLOW, ALLOW, ALLOW),
        "shared": (ALLOW, ALLOW, ALLOW),
        "elsewhere": (NOT_FOUND,) * 3,
        "other": (NOT_FOUND,) * 3,
    },
    "editor": {
        "loose": (ALLOW, ALLOW, FORBIDDEN),
        "in_top": (ALLOW, ALLOW, ALLOW),  # its owner
        "folder_top": (ALLOW, ALLOW, FORBIDDEN),
        "shared": (ALLOW, ALLOW, FORBIDDEN),
        "elsewhere": (NOT_FOUND,) * 3,
    },
    "viewer": {
        "loose": (ALLOW, FORBIDDEN, FORBIDDEN),
        "in_sub": (ALLOW, FORBIDDEN, FORBIDDEN),
        "shared": (ALLOW, FORBIDDEN, FORBIDDEN),
        "other": (NOT_FOUND,) * 3,
    },
    "analyst": {  # viewer through a group
        "in_top": (ALLOW, FORBIDDEN, FORBIDDEN),
        "shared": (ALLOW, FORBIDDEN, FORBIDDEN),
    },
    "owner": {  # a viewer who owns `loose`
        "loose": (ALLOW, ALLOW, ALLOW),
        "in_top": (ALLOW, FORBIDDEN, FORBIDDEN),
    },
    "grantee": {  # not a member; `edit` on folder_top
        "folder_top": (ALLOW, ALLOW, FORBIDDEN),
        "folder_sub": (ALLOW, ALLOW, FORBIDDEN),
        "in_top": (ALLOW, ALLOW, FORBIDDEN),
        "in_sub": (ALLOW, ALLOW, FORBIDDEN),
        "loose": (NOT_FOUND,) * 3,
        "shared": (NOT_FOUND,) * 3,
    },
    "reviewer": {  # not a member; `view` on in_sub through a group
        "in_sub": (ALLOW, FORBIDDEN, FORBIDDEN),
        "in_top": (NOT_FOUND,) * 3,
        "folder_sub": (NOT_FOUND,) * 3,
    },
    "promoted": {  # a viewer with `manage` on folder_sub
        "in_sub": (ALLOW, ALLOW, ALLOW),
        "folder_sub": (ALLOW, ALLOW, ALLOW),
        "in_top": (ALLOW, FORBIDDEN, FORBIDDEN),
    },
    "outsider": {
        "elsewhere": (ALLOW, ALLOW, ALLOW),
        "loose": (NOT_FOUND,) * 3,
        "folder_top": (NOT_FOUND,) * 3,
        "shared": (NOT_FOUND,) * 3,
    },
    "platform": {  # no implicit access to workspace data (NFR-SEC-041)
        "loose": (NOT_FOUND,) * 3,
        "in_top": (NOT_FOUND,) * 3,
        "folder_top": (NOT_FOUND,) * 3,
        "shared": (NOT_FOUND,) * 3,
        "elsewhere": (NOT_FOUND,) * 3,
    },
}


@pytest.mark.req("FR-WS-031")
@pytest.mark.req("FR-WS-032")
@pytest.mark.req("NFR-SEC-004")
@pytest.mark.req("NFR-SEC-041")
@pytest.mark.parametrize(
    ("persona", "target"),
    [(persona, target) for persona, row in TABLE.items() for target in row],
)
async def test_the_decision_table_holds(world: World, persona: str, target: str) -> None:
    who = await context(world, persona)
    assert who is not None
    found = tuple([await answer(world, who, level, target) for level in LEVELS])
    assert found == TABLE[persona][target]


@pytest.mark.req("FR-WS-030")
async def test_without_any_grant_every_request_is_refused(world: World) -> None:
    await world.user("nobody")
    who = await context(world, "nobody")
    assert who is not None
    for target in ("loose", "in_top", "in_sub", "folder_top", "folder_sub", "shared", "other"):
        for level in LEVELS:
            assert await answer(world, who, level, target) == NOT_FOUND


async def test_a_deleted_or_unknown_target_is_not_found(world: World) -> None:
    who = await context(world, "wadmin")
    assert who is not None
    assert await answer(world, who, "view", "deleted") == NOT_FOUND
    world.ids["unknown"] = uuid.uuid7()
    assert await answer(world, who, "view", "unknown") == NOT_FOUND


async def test_everything_in_a_deleted_folder_is_not_found(world: World) -> None:
    who = await context(world, "wadmin")
    assert who is not None
    await world.run(
        update(tables.folder)
        .where(tables.folder.c.id == world["folder_sub"])
        .values(deleted_at=NOW)
    )
    world.ids["folder_missing"] = uuid.uuid7()
    for target in ("folder_sub", "in_sub", "folder_missing"):
        assert await answer(world, who, "view", target) == NOT_FOUND
    assert await answer(world, who, "view", "folder_top") == ALLOW
    async with world.database.transaction() as connection:
        listed = set(
            (
                await connection.execute(
                    select(tables.object_.c.id).where(authz.visible(who, "view"))
                )
            ).scalars()
        )
    assert world["in_sub"] not in listed and world["in_top"] in listed


async def test_a_deactivated_or_unknown_user_has_no_context(world: World) -> None:
    assert await context(world, "deactivated") is None
    world.ids["ghost"] = uuid.uuid7()
    assert await context(world, "ghost") is None


@pytest.mark.req("NFR-SEC-041")
async def test_the_platform_flag_needs_the_admin_scope_with_a_token(world: World) -> None:
    by_session = await context(world, "platform")
    plain = await context(world, "platform", scopes={"read", "write"})
    admin = await context(world, "platform", scopes={"read", "admin"})
    lent = await context(world, "editor", scopes={"admin"})
    assert by_session is not None and plain is not None and admin is not None
    assert lent is not None
    assert by_session.is_platform_admin and admin.is_platform_admin
    assert not plain.is_platform_admin and not lent.is_platform_admin


# --- Criterion 9: a token's scope only narrows --------------------------------------------


async def test_a_token_scope_only_narrows_what_its_owner_may_do(world: World) -> None:
    read = await context(world, "wadmin", scopes={"read"})
    write = await context(world, "wadmin", scopes={"read", "write"})
    lent = await context(world, "viewer", scopes={"read", "write", "run", "admin"})
    assert read is not None and write is not None and lent is not None
    assert await answer(world, read, "view", "loose") == ALLOW
    assert await answer(world, read, "edit", "loose") == FORBIDDEN
    assert await answer(world, write, "manage", "loose") == ALLOW
    assert await answer(world, write, "view", "loose", scope="run") == FORBIDDEN
    # Every scope gives a viewer nothing more than viewing.
    assert await answer(world, lent, "view", "loose") == ALLOW
    assert await answer(world, lent, "edit", "loose") == FORBIDDEN
    assert await answer(world, lent, "view", "elsewhere") == NOT_FOUND


async def test_a_token_bound_to_a_workspace_sees_nothing_elsewhere(world: World) -> None:
    await world.member("other", "editor", "viewer")
    bound = await context(world, "editor", scopes={"read"}, workspace_id=world["shared"])
    free = await context(world, "editor", scopes={"read"})
    assert bound is not None and free is not None
    assert await answer(world, free, "view", "elsewhere") == ALLOW
    assert await answer(world, bound, "view", "elsewhere") == NOT_FOUND
    assert await answer(world, bound, "view", "other") == NOT_FOUND
    assert await answer(world, bound, "view", "in_top") == ALLOW
    assert await answer(world, bound, "view", "shared") == ALLOW


# --- Criterion 8: only authz builds a context ---------------------------------------------


def test_a_security_context_cannot_be_built_outside_authz() -> None:
    with pytest.raises(TypeError):
        authz.SecurityContext(  # type: ignore[call-arg]
            user_id=uuid.uuid7(),
            group_ids=frozenset(),
            is_platform_admin=True,
            roles={},
            workspaces=frozenset(),
            auth=Auth.session(),
        )


def test_a_security_context_needs_the_key_of_authz() -> None:
    with pytest.raises(TypeError, match="built by authz only"):
        authz.SecurityContext(
            key=object(),
            user_id=uuid.uuid7(),
            group_ids=frozenset(),
            is_platform_admin=True,
            roles={},
            workspaces=frozenset(),
            auth=Auth.session(),
        )


async def test_a_context_cannot_be_copied_with_changes_or_changed(world: World) -> None:
    who = await context(world, "viewer")
    assert who is not None
    with pytest.raises(TypeError, match="key"):
        dataclasses.replace(who, is_platform_admin=True)  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        who.roles[world["shared"]] = "administrator"  # type: ignore[index]
    with pytest.raises(TypeError):
        who.attributes["region"] = "all"  # type: ignore[index]
    assert not hasattr(who, "key")


async def test_a_cycle_of_folders_ends_the_search(world: World) -> None:
    """No endpoint makes one yet; a cycle must still never hang a decision or a listing."""
    await world.run(
        update(tables.folder)
        .where(tables.folder.c.id == world["folder_top"])
        .values(parent_id=world["folder_sub"])
    )
    who = await context(world, "grantee")
    assert who is not None
    assert await answer(world, who, "edit", "in_sub") == ALLOW
    async with world.database.transaction() as connection:
        listed = set(
            (
                await connection.execute(
                    select(tables.object_.c.id).where(authz.visible(who, "edit"))
                )
            ).scalars()
        )
    assert listed == {world["in_top"], world["in_sub"]}


async def test_a_grant_counts_only_in_its_targets_workspace(world: World) -> None:
    await world.user("stray")
    await world.run(
        insert(tables.permission).values(
            id=uuid.uuid7(),
            workspace_id=world["other"],
            target_id=world["loose"],
            target_type="object",
            principal_id=world["stray"],
            principal_type="user",
            level="manage",
        )
    )
    who = await context(world, "stray")
    assert who is not None
    assert await answer(world, who, "view", "loose") == NOT_FOUND
    async with world.database.transaction() as connection:
        listed = list(
            (
                await connection.execute(
                    select(tables.object_.c.id).where(authz.visible(who, "view"))
                )
            ).scalars()
        )
    assert listed == []


def test_a_module_importing_the_context_directly_breaks_the_boundary_lint() -> None:
    path = Path(__file__).resolve().parents[2] / "tools/lint/python_boundaries.py"
    spec = importlib.util.spec_from_file_location("python_boundaries", path)
    assert spec is not None and spec.loader is not None
    python_boundaries = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(python_boundaries)
    assert python_boundaries.violation(
        "datalab_api.catalogue.service", "services/api", "datalab_api.authz.context.SecurityContext"
    )
    assert not python_boundaries.violation(
        "datalab_api.catalogue.service", "services/api", "datalab_api.authz.service.SecurityContext"
    )


# --- Criterion 5 and the enforcement helper ------------------------------------------------


async def test_a_refusal_answers_404_when_hidden_and_403_when_visible_and_is_audited(
    world: World,
) -> None:
    clock = ManualClock(NOW)
    viewer = await context(world, "viewer")
    assert viewer is not None
    runtime = world.database.runtime()
    with pytest.raises(PermissionDeniedError):
        await authz.check(
            runtime,
            viewer,
            authz.Action("manage", event="permission.granted"),
            authz.Target.object(world["loose"]),
            clock=clock,
        )
    with pytest.raises(NotFoundError) as hidden:
        await authz.check(
            runtime,
            viewer,
            authz.Action("view", event="permission.granted"),
            authz.Target.object(world["elsewhere"]),
            clock=clock,
        )
    with pytest.raises(NotFoundError) as missing:
        await authz.check(
            runtime,
            viewer,
            authz.Action("view"),
            authz.Target.object(uuid.uuid7()),
            clock=clock,
        )
    # A hidden object and a missing one are the same answer.
    assert type(hidden.value) is type(missing.value)
    assert hidden.value.code == missing.value.code
    await authz.check(
        runtime, viewer, authz.Action("view"), authz.Target.object(world["loose"]), clock=clock
    )
    async with world.database.transaction() as connection:
        events = list(await connection.execute(select(tables.audit_event)))
    assert [(row.event, row.outcome) for row in events] == [
        ("permission.granted", "denied"),
        ("permission.granted", "denied"),
    ]
    assert events[0].details == {"target_id": str(world["loose"]), "target_type": "object"}
    assert events[0].actor_id == world["viewer"]


# --- The listing filter agrees with the decision -------------------------------------------


@pytest.mark.parametrize("persona", list(TABLE))
@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.req("FR-WS-030")
async def test_the_listing_filter_agrees_with_the_decision(
    world: World, persona: str, level: authz.Level
) -> None:
    who = await context(world, persona)
    assert who is not None
    async with world.database.transaction() as connection:
        listed = set(
            (
                await connection.execute(
                    select(tables.object_.c.id).where(authz.visible(who, level))
                )
            ).scalars()
        )
        everything = list((await connection.execute(select(tables.object_.c.id))).scalars())
        allowed = {
            object_id
            for object_id in everything
            if (
                await authz.decide(
                    connection, who, authz.Action(level), authz.Target.object(object_id)
                )
            ).allowed
        }
    assert listed == allowed


async def test_a_bound_token_lists_only_its_workspace(world: World) -> None:
    await world.member("other", "editor", "viewer")
    bound = await context(world, "editor", scopes={"read"}, workspace_id=world["shared"])
    read_only = await context(world, "editor", scopes={"read"})
    assert bound is not None and read_only is not None
    async with world.database.transaction() as connection:
        listed = set(
            (
                await connection.execute(
                    select(tables.object_.c.workspace_id).where(authz.visible(bound, "view"))
                )
            ).scalars()
        )
        editable = list(
            (
                await connection.execute(
                    select(tables.object_.c.id).where(authz.visible(read_only, "edit"))
                )
            ).scalars()
        )
    assert listed == {world["shared"]}
    assert editable == []  # a read token edits nothing


# --- Property: grants only add --------------------------------------------------------------


@pytest.mark.req("FR-WS-032")
def test_adding_a_grant_never_removes_access_and_removing_one_never_adds() -> None:
    """Over random facts (fixed seed), the effective level is monotonic in the grants."""
    generator = random.Random(20261121)  # noqa: S311 - a test's fixed seed, not a secret
    user, groups = uuid.uuid7(), [uuid.uuid7() for _ in range(3)]
    principals = [user, *groups, uuid.uuid7()]
    rank = {None: -1, "view": 0, "edit": 1, "manage": 2}
    for _ in range(2000):
        role = generator.choice([None, "viewer", "editor", "administrator"])
        grants = [
            core.Grant(generator.choice(principals), generator.choice(LEVELS))
            for _ in range(generator.randint(0, 4))
        ]
        owner = generator.choice([user, None])
        facts = core.Facts(workspace_id=uuid.UUID(int=1), owner_id=owner, grants=tuple(grants))
        before = core.effective_level(user, frozenset(groups), role, facts)
        added = core.Grant(generator.choice(principals), generator.choice(LEVELS))
        after = core.effective_level(
            user, frozenset(groups), role, core.Facts(facts.workspace_id, owner, (*grants, added))
        )
        assert rank[after] >= rank[before]
        if grants:
            kept = list(grants)
            kept.pop(generator.randrange(len(kept)))
            fewer = core.effective_level(
                user, frozenset(groups), role, core.Facts(facts.workspace_id, owner, tuple(kept))
            )
            assert rank[fewer] <= rank[before]
