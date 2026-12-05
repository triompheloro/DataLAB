# SPDX-License-Identifier: AGPL-3.0-or-later
"""The metadata database foundation against a real PostgreSQL (WP-M1-04)."""

import asyncio
import json
import re
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from datalab_api.db import migrate, tables
from datalab_common.database import Database
from datalab_common.sql import quote_identifier
from datalab_common.testing_postgres import DatabaseFactory, ScratchDatabase
from sqlalchemy import Connection, insert, select, text
from sqlalchemy.exc import IntegrityError, ProgrammingError

pytestmark = pytest.mark.anyio

ROOT = Path(__file__).resolve().parents[2]
# Each migration describes the tables it creates beside it; together they describe the schema.
DESCRIPTIONS = sorted(
    (ROOT / "services/api/datalab_api/db/migrations/versions").glob("*.schema.json")
)
DATA_MODEL = ROOT / "docs/02-architecture/data-model.md"
# data-model.md writes PostgreSQL types; information_schema names them by their internal names.
TYPES = {
    "uuid": "uuid",
    "int": "int4",
    "bigint": "int8",
    "text": "text",
    "bool": "bool",
    "timestamptz": "timestamptz",
    "jsonb": "jsonb",
    "text[]": "_text",
    "uuid[]": "_uuid",
    "tsvector": "tsvector",
    "bytea": "bytea",
    "inet": "inet",
    "cidr": "cidr",
}
ENTITY = re.compile(r"^    ([A-Z_]+) \{\n(.*?)\n    \}", re.MULTILINE | re.DOTALL)
ATTRIBUTE = re.compile(r"^\s+(\S+)\s+(\w+)")


async def columns(database: Database) -> dict[str, dict[str, str]]:
    query = text(
        "SELECT table_name, column_name, udt_name, is_nullable FROM information_schema.columns "
        "WHERE table_schema = current_schema() AND table_name <> 'alembic_version' "
        "ORDER BY table_name, ordinal_position"
    )
    async with database.transaction() as connection:
        rows = (await connection.execute(query)).all()
    found: dict[str, dict[str, str]] = {}
    for table, column, kind, nullable in rows:
        found.setdefault(table, {})[column] = kind + ("" if nullable == "NO" else " null")
    return found


def data_model() -> dict[str, dict[str, str]]:
    """Every entity of data-model.md's diagrams, with column types."""
    text_of_model = DATA_MODEL.read_text(encoding="utf-8")
    entities = {}
    for name, body in ENTITY.findall(text_of_model):
        entities[name.lower()] = {
            match[2]: TYPES[match[1]]
            for line in body.splitlines()
            if (match := ATTRIBUTE.match(line)) and match[1] in TYPES
        }
    return entities


async def test_migrations_create_the_schema_on_an_empty_database(database: Database) -> None:
    assert await columns(database) == {}
    assert await migrate.pending(database.engine)
    await migrate.upgrade(database.engine)
    assert not await migrate.pending(database.engine)
    assert set(await columns(database)) == {table.name for table in tables.metadata.sorted_tables}


async def test_running_migrations_again_changes_nothing(database: Database) -> None:
    await migrate.upgrade(database.engine)
    before = await columns(database)
    await migrate.upgrade(database.engine)
    assert await columns(database) == before
    async with database.transaction() as connection:
        versions = (await connection.execute(text("SELECT version_num FROM alembic_version"))).all()
    assert versions == [(migrate.head(),)]


async def test_the_schema_matches_its_description_and_the_data_model(database: Database) -> None:
    await migrate.upgrade(database.engine)
    described: dict[str, dict[str, str]] = {}
    for description in DESCRIPTIONS:
        # A later migration may add columns to a table an earlier one created.
        for table, added in json.loads(description.read_text(encoding="utf-8")).items():
            described.setdefault(table, {}).update(added)
    assert await columns(database) == described
    without_nullability = {
        table: {column: kind.removesuffix(" null") for column, kind in found.items()}
        for table, found in described.items()
    }
    model = data_model()
    assert without_nullability == {table: model[table] for table in without_nullability}


async def test_the_table_definitions_match_the_migrated_schema(database: Database) -> None:
    await migrate.upgrade(database.engine)

    def differences(connection: Connection) -> list[object]:
        context = MigrationContext.configure(connection, opts={"compare_type": True})
        return list(compare_metadata(context, tables.metadata))

    async with database.engine.connect() as connection:
        assert await connection.run_sync(differences) == []


async def test_two_tests_in_parallel_never_see_each_others_rows(
    database_factory: DatabaseFactory,
) -> None:
    first, second = await database_factory(), await database_factory()
    await asyncio.gather(migrate.upgrade(first.engine), migrate.upgrade(second.engine))

    async def add_and_list(database: Database, name: str) -> list[str]:
        async with database.transaction() as connection:
            await connection.execute(
                insert(tables.group).values(id=uuid.uuid7(), name=name, origin="local")
            )
            await asyncio.sleep(0.05)  # let the other insert run meanwhile
            return list((await connection.execute(select(tables.group.c.name))).scalars())

    seen = await asyncio.gather(add_and_list(first, "first"), add_and_list(second, "second"))
    assert list(seen) == [["first"], ["second"]]


async def migrated(database: Database) -> Database:
    await migrate.upgrade(database.engine)
    return database


async def a_user(connection: object, email: str = "ada@example.org") -> uuid.UUID:
    identifier = uuid.uuid7()
    await connection.execute(  # type: ignore[attr-defined]  # an AsyncConnection
        insert(tables.user).values(
            id=identifier,
            email=email,
            display_name="Ada",
            subject=f"sub-{identifier}",
            origin="local",
        )
    )
    return identifier


@pytest.mark.req("NFR-SEC-008")
async def test_values_are_bound_parameters_never_sql_text(database: Database) -> None:
    await migrated(database)
    hostile = 'x\'); DROP TABLE "user"; --'
    async with database.transaction() as connection:
        await connection.execute(
            insert(tables.group).values(id=uuid.uuid7(), name=hostile, origin="local")
        )
        stored = (
            await connection.execute(
                text('SELECT name FROM "group" WHERE name = :name'), {"name": hostile}
            )
        ).scalar_one()
        assert stored == hostile
        assert (await connection.execute(text('SELECT count(*) FROM "user"'))).scalar_one() == 0


async def test_emails_are_unique_ignoring_case(database: Database) -> None:
    await migrated(database)
    async with database.transaction() as connection:
        await a_user(connection, "Ada@Example.org")
    with pytest.raises(IntegrityError, match="uq_user_email_lower"):
        async with database.transaction() as connection:
            await a_user(connection, "ada@example.ORG")


async def test_enumerated_columns_accept_only_their_values(database: Database) -> None:
    await migrated(database)
    with pytest.raises(IntegrityError, match="ck_group_origin"):
        async with database.transaction() as connection:
            await connection.execute(
                insert(tables.group).values(id=uuid.uuid7(), name="g", origin="elsewhere")
            )


async def test_a_capability_grant_names_a_role_or_a_principal_never_both(
    database: Database,
) -> None:
    await migrated(database)
    workspace = uuid.uuid7()
    async with database.transaction() as connection:
        await connection.execute(insert(tables.workspace).values(id=workspace, name="Sales"))
        await connection.execute(
            insert(tables.workspace_permission).values(
                id=uuid.uuid7(),
                workspace_id=workspace,
                principal_type="role",
                role="editor",
                capability="code.run",
                allowed=False,
            )
        )
    with pytest.raises(IntegrityError, match="ck_workspace_permission_principal"):
        async with database.transaction() as connection:
            await connection.execute(
                insert(tables.workspace_permission).values(
                    id=uuid.uuid7(),
                    workspace_id=workspace,
                    principal_type="role",
                    role="editor",
                    principal_id=uuid.uuid7(),
                    capability="code.run",
                    allowed=True,
                )
            )
    with pytest.raises(IntegrityError, match="uq_workspace_permission_grant"):
        async with database.transaction() as connection:
            await connection.execute(
                insert(tables.workspace_permission).values(
                    id=uuid.uuid7(),
                    workspace_id=workspace,
                    principal_type="role",
                    role="editor",
                    capability="code.run",
                    allowed=True,
                )
            )
    with pytest.raises(IntegrityError, match="ck_workspace_permission_capability"):
        async with database.transaction() as connection:
            await connection.execute(
                insert(tables.workspace_permission).values(
                    id=uuid.uuid7(),
                    workspace_id=workspace,
                    principal_type="role",
                    role="viewer",
                    capability="run_code",
                    allowed=True,
                )
            )


async def test_api_tokens_need_known_scopes_and_at_most_a_year(database: Database) -> None:
    await migrated(database)
    now = datetime(2026, 11, 17, tzinfo=UTC)
    async with database.transaction() as connection:
        user = await a_user(connection)

    def token(scopes: list[str], lifetime: timedelta) -> dict[str, object]:
        return {
            "id": uuid.uuid7(),
            "user_id": user,
            "name": "ci",
            "token_hash": bytes(32),
            "scopes": scopes,
            "created_at": now,
            "expires_at": now + lifetime,
        }

    for scopes, lifetime, constraint in [
        ([], timedelta(days=1), "ck_api_token_scopes"),
        (["read", "delete"], timedelta(days=1), "ck_api_token_scopes"),
        (["read"], timedelta(days=367), "ck_api_token_lifetime"),
    ]:
        with pytest.raises(IntegrityError, match=constraint):
            async with database.transaction() as connection:
                await connection.execute(insert(tables.api_token).values(token(scopes, lifetime)))
    async with database.transaction() as connection:
        await connection.execute(
            insert(tables.api_token).values(token(["read", "run"], timedelta(days=365)))
        )


async def test_folder_names_are_unique_within_a_parent_including_the_root(
    database: Database,
) -> None:
    await migrated(database)
    workspace = uuid.uuid7()
    async with database.transaction() as connection:
        await connection.execute(insert(tables.workspace).values(id=workspace, name="Sales"))
        await connection.execute(
            insert(tables.folder).values(id=uuid.uuid7(), workspace_id=workspace, name="Reports")
        )
    with pytest.raises(IntegrityError, match="uq_folder_workspace_id_parent_id_name"):
        async with database.transaction() as connection:
            await connection.execute(
                insert(tables.folder).values(
                    id=uuid.uuid7(), workspace_id=workspace, name="Reports"
                )
            )


async def test_a_failed_transaction_leaves_nothing(database: Database) -> None:
    await migrated(database)
    with pytest.raises(RuntimeError):
        async with database.transaction() as connection:
            await connection.execute(
                insert(tables.group).values(id=uuid.uuid7(), name="kept?", origin="local")
            )
            raise RuntimeError
    async with database.transaction() as connection:
        assert (await connection.execute(select(tables.group))).all() == []


async def test_a_reachable_database_is_reported_so(database: Database) -> None:
    assert await database.reachable()


async def test_the_services_role_changes_rows_never_the_schema(database: ScratchDatabase) -> None:
    await migrated(database)
    runtime = database.runtime()
    async with runtime.transaction() as connection:
        await connection.execute(
            insert(tables.group).values(id=uuid.uuid7(), name="Finance", origin="local")
        )
        assert (await connection.execute(select(tables.group.c.name))).scalars().all() == [
            "Finance"
        ]
    for statement in (
        "CREATE TABLE intruder (id int)",
        "CREATE TEMPORARY TABLE intruder (id int)",
        'DROP TABLE "group"',
        'TRUNCATE "group"',
        'ALTER TABLE "group" ADD COLUMN extra text',
    ):
        with pytest.raises(ProgrammingError, match=r"permission denied|must be owner"):
            async with runtime.transaction() as connection:
                await connection.execute(text(statement))


async def test_the_services_role_sees_pending_migrations(database: ScratchDatabase) -> None:
    assert await migrate.pending(database.runtime().engine)
    await migrated(database)
    assert not await migrate.pending(database.runtime().engine)


async def test_a_local_and_a_federated_group_may_share_a_name(database: Database) -> None:
    await migrated(database)
    async with database.transaction() as connection:
        for origin in ("local", "federated"):
            await connection.execute(
                insert(tables.group).values(id=uuid.uuid7(), name="Finance", origin=origin)
            )
    with pytest.raises(IntegrityError, match="uq_group_origin_name"):
        async with database.transaction() as connection:
            await connection.execute(
                insert(tables.group).values(id=uuid.uuid7(), name="Finance", origin="local")
            )


async def test_a_folder_or_object_cannot_point_into_another_workspace(database: Database) -> None:
    await migrated(database)
    first, second, parent, owner = uuid.uuid7(), uuid.uuid7(), uuid.uuid7(), uuid.uuid7()
    async with database.transaction() as connection:
        await connection.execute(
            insert(tables.workspace),
            [
                {"id": first, "name": "A"},
                {"id": second, "name": "B"},
            ],
        )
        await connection.execute(
            insert(tables.folder).values(id=parent, workspace_id=first, name="Shared")
        )
        await connection.execute(
            insert(tables.user).values(
                id=owner, email="o@example.org", display_name="O", subject="o", origin="local"
            )
        )
    with pytest.raises(IntegrityError, match="fk_folder_parent"):
        async with database.transaction() as connection:
            await connection.execute(
                insert(tables.folder).values(
                    id=uuid.uuid7(), workspace_id=second, parent_id=parent, name="Child"
                )
            )
    with pytest.raises(IntegrityError, match="fk_object_folder"):
        async with database.transaction() as connection:
            await connection.execute(
                insert(tables.object_).values(
                    id=uuid.uuid7(),
                    workspace_id=second,
                    folder_id=parent,
                    type="sheet",
                    name="Budget",
                    owner_id=owner,
                )
            )


# What the services' role may do on each table (data-model.md, "Conventions for the schema"). A new
# table, or a migration that grants more or less, fails until this map says so.
PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")
ROW_ACCESS = {"SELECT", "INSERT", "UPDATE", "DELETE"}
# Audit rows are written and read, never changed or removed (FR-WS-052).
APPEND_ONLY = {"audit_event", "audit_checkpoint"}
EXPECTED_PRIVILEGES = {
    **{table.name: ROW_ACCESS for table in tables.metadata.sorted_tables},
    **{name: {"SELECT", "INSERT"} for name in APPEND_ONLY},
    # Written once at the start of a sign-in, deleted at its callback, never changed.
    "sign_in_request": {"SELECT", "INSERT", "DELETE"},
    # Documents (#158): the API service creates a document and reads what the sync service
    # writes; it publishes the token keys and moves the inbox into the chain, and deletes nothing
    # else (a document goes with its object by the foreign key).
    "document": {"SELECT", "INSERT"},
    "doc_update": {"SELECT"},
    "doc_session": {"SELECT"},
    # Versions (#172): written, never changed or removed; a version goes with its document.
    "doc_version": {"SELECT", "INSERT"},
    # Commands (#172, decision 2): written by the API service, answered by the sync service.
    "doc_command": {"SELECT", "INSERT"},
    "token_key": {"SELECT", "INSERT", "DELETE"},
    # Datasets (WP-M2-02): a dataset goes with its object by the foreign key; a version is
    # inserted, removed by retention or purge, and only `pinned` and `expires_at` change (a
    # column grant, so no table-wide UPDATE).
    "dataset": {"SELECT", "INSERT", "UPDATE"},
    "dataset_version": {"SELECT", "INSERT", "DELETE"},
    # Uploads (WP-M2-03): inserted; only the state, what a parse found and the replacement change
    # (a column grant), and a row goes with its workspace by the foreign key.
    "upload": {"SELECT", "INSERT"},
    # Connections (WP-M2-04): inserted; only the settings and the sealed credentials change (a
    # column grant), and a row goes with its object by the foreign key.
    "connection": {"SELECT", "INSERT"},
    "audit_inbox": {"SELECT", "DELETE"},
    # A setting is set and changed, never removed: absent means its default (#57).
    "platform_setting": {"SELECT", "INSERT", "UPDATE"},
    "alembic_version": {"SELECT"},
}


async def test_the_application_role_has_exactly_the_expected_privileges(
    database: ScratchDatabase,
) -> None:
    await migrated(database)
    found = {}
    async with database.transaction() as connection:
        for table in EXPECTED_PRIVILEGES:
            found[table] = {
                privilege
                for privilege in PRIVILEGES
                if (
                    await connection.execute(
                        text("SELECT has_table_privilege('datalab_app', :table, :privilege)"),
                        {"table": quote_identifier(table), "privilege": privilege},
                    )
                ).scalar_one()
            }
    assert found == EXPECTED_PRIVILEGES
    assert set(EXPECTED_PRIVILEGES) - {"alembic_version"} == {
        table.name for table in tables.metadata.sorted_tables
    }
