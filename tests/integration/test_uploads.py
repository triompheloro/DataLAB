# SPDX-License-Identifier: AGPL-3.0-or-later
"""Uploads and parsing through the API (WP-M2-03, acceptance criteria 2 to 6; FR-PREP-001 to -003,
FR-PREP-010, NFR-SEC-009, NFR-SEC-008). The parser runs as a separate process of the repository
(`FakeLauncher`); the real sandbox is in tests/security/test_parser_sandbox.py."""

import ast
import json
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest
from datalab_api.db import tables
from datalab_api.prepare import files
from sqlalchemy import select

from .conftest import ApiSite
from .fake_launcher import FakeLauncher
from .parsing import csv_bytes, rewritten_zip, sales_workbook
from .test_catalogue_objects import events, team

pytestmark = pytest.mark.anyio

CSV = csv_bytes("id;name;amount\n1;ana;1.5\n2;bob;2\n")


@pytest.fixture
def launcher_client(tmp_path: Path) -> FakeLauncher:
    return FakeLauncher(tmp_path / "storage")


@pytest.fixture
def small_parts(monkeypatch: pytest.MonkeyPatch) -> None:
    """Parts of 64 bytes, so that a few lines make several."""
    monkeypatch.setattr(files, "PART_BYTES", 64)


async def declare(
    client: httpx.AsyncClient, workspace_id: uuid.UUID, size: int, name: str = "data.csv"
) -> httpx.Response:
    return await client.post(
        "/api/v1/uploads",
        json={"workspace_id": str(workspace_id), "filename": name, "size_bytes": size},
    )


async def send(
    client: httpx.AsyncClient,
    upload: dict[str, Any],
    content: bytes,
    *,
    only: set[int] | None = None,
) -> None:
    size = upload["part_bytes"]
    for number in range(1, upload["part_count"] + 1):
        if only is not None and number not in only:
            continue
        part = content[(number - 1) * size : number * size]
        answer = await client.put(
            f"/api/v1/uploads/{upload['id']}/parts/{number}",
            content=part,
            headers={"Content-Type": "application/octet-stream"},
        )
        assert answer.status_code == 204, answer.text


async def upload_file(
    client: httpx.AsyncClient, workspace_id: uuid.UUID, content: bytes, name: str = "data.csv"
) -> dict[str, Any]:
    """Declare, send in parts and complete a file; the completed upload."""
    declared = await declare(client, workspace_id, len(content), name)
    assert declared.status_code == 201, declared.text
    upload = declared.json()
    await send(client, upload, content)
    done = await client.post(f"/api/v1/uploads/{upload['id']}/complete")
    assert done.status_code == 200, done.text
    return dict(done.json())


# --- Criterion 5: the size limit, permission and audit -------------------------------------


@pytest.mark.req("FR-PREP-001", "NFR-SEC-008")
async def test_a_file_is_sent_in_parts_and_joined_into_the_raw_file(
    api_site: ApiSite, small_parts: None, tmp_path: Path
) -> None:
    workspace_id, _ = await team(api_site)
    content = CSV * 4
    async with await api_site.session("bob") as bob:
        declared = await declare(bob, workspace_id, len(content))
        assert declared.status_code == 201
        upload = declared.json()
        assert declared.headers["Location"] == f"/api/v1/uploads/{upload['id']}"
        assert (upload["part_bytes"], upload["state"]) == (64, "receiving")
        assert upload["part_count"] == -(-len(content) // 64) > 1
        await send(bob, upload, content)
        done = await bob.post(f"/api/v1/uploads/{upload['id']}/complete")
    assert done.status_code == 200
    assert done.json()["state"] == "complete"
    stored = tmp_path / "storage" / "uploads" / str(workspace_id) / upload["id"]
    assert (stored / "original").read_bytes() == content
    # Under a generated name, with no sign of the file's own name; the parts are gone.
    assert sorted(p.name for p in stored.iterdir()) == ["original"]


@pytest.mark.req("FR-PREP-001")
async def test_a_part_sent_again_replaces_it_and_missing_parts_are_listed_on_complete(
    api_site: ApiSite, small_parts: None
) -> None:
    workspace_id, _ = await team(api_site)
    content = CSV * 8
    async with await api_site.session("bob") as bob:
        upload = (await declare(bob, workspace_id, len(content))).json()
        count = upload["part_count"]
        await send(bob, upload, content, only={1, 2, 3})
        await send(bob, upload, content, only={2})  # a retry
        refused = await bob.post(f"/api/v1/uploads/{upload['id']}/complete")
        assert refused.status_code == 422
        missing = [p["path"] for p in refused.json()["errors"]]
        assert missing == [f"/parts/{n}" for n in range(4, count + 1)]
        await send(bob, upload, content, only=set(range(4, count + 1)))
        assert (await bob.post(f"/api/v1/uploads/{upload['id']}/complete")).status_code == 200
        # Completing again is the same answer; a part after completion is refused.
        assert (await bob.post(f"/api/v1/uploads/{upload['id']}/complete")).status_code == 200
        late = await bob.put(
            f"/api/v1/uploads/{upload['id']}/parts/1",
            content=content[:64],
            headers={"Content-Type": "application/octet-stream"},
        )
        assert late.status_code == 409


@pytest.mark.req("FR-PREP-001", "NFR-SEC-008")
async def test_a_part_of_the_wrong_size_is_refused_and_stored_nowhere(
    api_site: ApiSite, small_parts: None, tmp_path: Path
) -> None:
    workspace_id, _ = await team(api_site)
    async with await api_site.session("bob") as bob:
        upload = (await declare(bob, workspace_id, 100)).json()
        url = f"/api/v1/uploads/{upload['id']}/parts"
        headers = {"Content-Type": "application/octet-stream"}
        too_big = await bob.put(f"{url}/1", content=b"x" * 65, headers=headers)
        too_small = await bob.put(f"{url}/1", content=b"x" * 63, headers=headers)
        last_wrong = await bob.put(f"{url}/2", content=b"x" * 35, headers=headers)
        beyond = await bob.put(f"{url}/3", content=b"x" * 10, headers=headers)
    assert (too_big.status_code, too_small.status_code) == (413, 422)
    assert too_small.json()["errors"][0]["code"] == "wrong_part_size"
    assert last_wrong.status_code == 422
    assert beyond.status_code == 422
    folder = tmp_path / "storage" / "uploads" / str(workspace_id) / upload["id"]
    assert not folder.exists() or list(folder.iterdir()) == []


@pytest.mark.req("FR-PREP-001")
async def test_a_file_above_the_size_limit_is_refused_before_any_byte_is_sent(
    api_site: ApiSite,
) -> None:
    workspace_id, _ = await team(api_site)
    async with await api_site.session("bob") as bob:
        over = await declare(bob, workspace_id, 5 * 1024**3 + 1)
        at_the_limit = await declare(bob, workspace_id, 5 * 1024**3)
        empty = await declare(bob, workspace_id, 0)
    assert over.status_code == 413
    assert over.json()["code"] == "payload_too_large"
    assert at_the_limit.status_code == 201
    assert empty.status_code == 400
    async with api_site.database.transaction() as connection:
        rows = (await connection.execute(select(tables.upload.c.size_bytes))).scalars().all()
    assert rows == [5 * 1024**3]


@pytest.mark.req("FR-PREP-001")
async def test_the_limit_is_the_administrators_setting(
    api_site: ApiSite, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace_id, _ = await team(api_site)
    transport = api_site.transport
    transport.app.state.upload_max_bytes = 1000  # type: ignore[attr-defined]
    async with await api_site.session("bob") as bob:
        assert (await declare(bob, workspace_id, 1001)).status_code == 413
        assert (await declare(bob, workspace_id, 1000)).status_code == 201


@pytest.mark.req("FR-PREP-001", "FR-WS-050")
async def test_a_viewer_gets_403_and_the_refusal_is_audited_and_nothing_is_created(
    api_site: ApiSite,
) -> None:
    workspace_id, people = await team(api_site)
    async with await api_site.session("carol") as carol:
        refused = await declare(carol, workspace_id, 10)
    assert refused.status_code == 403
    async with await api_site.session("dan") as dan:
        unknown = await declare(dan, workspace_id, 10)
    assert unknown.status_code == 404
    async with api_site.database.transaction() as connection:
        assert (await connection.execute(select(tables.upload.c.id))).all() == []
        denied = (
            await connection.execute(
                select(tables.audit_event).where(
                    tables.audit_event.c.event == "object.created",
                    tables.audit_event.c.outcome == "denied",
                )
            )
        ).all()
    assert [(e.actor_id, e.workspace_id) for e in denied] == [
        (people["carol"], workspace_id),
        (people["dan"], None),
    ]


@pytest.mark.req("FR-PREP-001", "FR-WS-050")
async def test_the_audit_events_carry_no_name_and_no_value(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    async with await api_site.session("bob") as bob:
        upload = await upload_file(bob, workspace_id, CSV, name="secret-salaries.csv")
    (created,) = await events(api_site, "object.created")
    (changed,) = await events(api_site, "object.details_changed")
    assert (created.object_type, created.object_id) == ("upload", uuid.UUID(upload["id"]))
    assert created.actor_id == people["bob"]
    assert created.details == {}
    assert changed.details == {"fields": ["state"]}
    dump = json.dumps([created.details, changed.details], default=str)
    assert "secret-salaries" not in dump


@pytest.mark.req("FR-PREP-001")
async def test_only_the_uploader_reaches_an_upload_and_everyone_else_gets_404(
    api_site: ApiSite,
) -> None:
    workspace_id, _ = await team(api_site)
    async with await api_site.session("bob") as bob:
        upload = (await declare(bob, workspace_id, 10)).json()
    base = f"/api/v1/uploads/{upload['id']}"
    for name in ("ada", "carol", "dan"):
        async with await api_site.session(name) as other:
            for path, method in (
                (f"{base}/parts/1", "PUT"),
                (f"{base}/complete", "POST"),
                (f"{base}/inspect", "POST"),
                (f"{base}/parse", "POST"),
            ):
                answer = await other.request(
                    method, path, content=b"x" if method == "PUT" else None
                )
                assert answer.status_code == 404, (name, path, answer.text)
    # The refused attempts at the parts and the completion are recorded.
    async with api_site.database.transaction() as connection:
        denied = (
            (
                await connection.execute(
                    select(tables.audit_event.c.event).where(
                        tables.audit_event.c.outcome == "denied"
                    )
                )
            )
            .scalars()
            .all()
        )
    assert denied.count("object.details_changed") == 9


@pytest.mark.req("FR-PREP-001")
async def test_an_uploader_who_lost_edit_access_is_refused(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    async with await api_site.session("bob") as bob:
        upload = (await declare(bob, workspace_id, 10)).json()
        async with api_site.database.transaction() as connection:
            await connection.execute(
                tables.workspace_member.update()
                .where(tables.workspace_member.c.principal_id == people["bob"])
                .values(role="viewer")
            )
        answer = await bob.post(f"/api/v1/uploads/{upload['id']}/complete")
    assert answer.status_code == 403


@pytest.mark.req("FR-PREP-001", "NFR-SEC-008")
async def test_a_part_must_be_an_octet_stream(api_site: ApiSite, small_parts: None) -> None:
    workspace_id, _ = await team(api_site)
    async with await api_site.session("bob") as bob:
        upload = (await declare(bob, workspace_id, 64)).json()
        url = f"/api/v1/uploads/{upload['id']}/parts/1"
        # Another size, whatever the type: the part has exactly the declared size.
        answer = await bob.put(url, json={"a": 1})
    assert answer.status_code == 415


# --- Criteria 2 and 4: inspect and parse go through the sandbox ---------------------------


async def completed(
    api_site: ApiSite, content: bytes = CSV, name: str = "data.csv"
) -> tuple[httpx.AsyncClient, uuid.UUID, dict[str, Any]]:
    workspace_id, _ = await team(api_site)
    bob = await api_site.session("bob")
    return bob, workspace_id, await upload_file(bob, workspace_id, content, name)


@pytest.mark.req("FR-PREP-002", "NFR-SEC-009")
async def test_inspect_returns_what_the_parser_detected_and_keeps_nothing(
    api_site: ApiSite, launcher_client: FakeLauncher, tmp_path: Path
) -> None:
    bob, workspace_id, upload = await completed(api_site)
    answer = await bob.post(f"/api/v1/uploads/{upload['id']}/inspect")
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["upload_id"] == upload["id"]
    assert body["detected"] == {
        "format": "csv",
        "encoding": "utf-8",
        "delimiter": ";",
        "quote": '"',
        "header_row": 1,
    }
    assert body["columns"] == [
        {"name": "id", "type": "integer"},
        {"name": "name", "type": "text"},
        {"name": "amount", "type": "float"},
    ]
    assert body["rows"] == [[1, "ana", 1.5], [2, "bob", 2.0]]
    assert body["row_count"] == 2
    folder = tmp_path / "storage" / "uploads" / str(workspace_id) / upload["id"]
    # No parsed file, and the folders of the sandbox are gone.
    assert sorted(p.name for p in folder.iterdir()) == ["original"]
    (call,) = launcher_client.created
    assert call["kind"] == "parser"
    assert call["token"] is None
    assert json.loads(call["job"]) == {"mode": "inspect"}
    # The sandbox saw the raw file and nothing else.
    assert launcher_client.inputs_seen == [["original"]]


@pytest.mark.req("FR-PREP-002")
async def test_an_override_changes_the_parse_and_the_job_carries_only_the_overrides(
    api_site: ApiSite, launcher_client: FakeLauncher
) -> None:
    bob, _, upload = await completed(api_site)
    answer = await bob.post(
        f"/api/v1/uploads/{upload['id']}/inspect",
        json={"delimiter": ",", "column_types": {"id;name;amount": "text"}},
    )
    assert answer.status_code == 200
    assert [c["name"] for c in answer.json()["columns"]] == ["id;name;amount"]
    assert json.loads(launcher_client.created[0]["job"]) == {
        "mode": "inspect",
        "delimiter": ",",
        "column_types": {"id;name;amount": "text"},
    }


@pytest.mark.req("FR-PREP-002", "NFR-SEC-008")
@pytest.mark.parametrize(
    "body",
    [
        {"delimiter": ";;"},
        {"unknown": 1},
        {"column_types": {"a": "money"}},
        {"header_row": -1},
        {"format": "pdf"},
        {"range": "A" * 100},
    ],
)
async def test_overrides_are_validated_before_any_sandbox_starts(
    api_site: ApiSite, launcher_client: FakeLauncher, body: dict[str, Any]
) -> None:
    bob, _, upload = await completed(api_site)
    answer = await bob.post(f"/api/v1/uploads/{upload['id']}/inspect", json=body)
    assert answer.status_code == 400
    assert launcher_client.created == []


@pytest.mark.req("FR-PREP-001", "FR-PREP-002", "NFR-SEC-009")
async def test_parse_keeps_the_parquet_file_and_records_the_columns(
    api_site: ApiSite, launcher_client: FakeLauncher, tmp_path: Path
) -> None:
    bob, workspace_id, upload = await completed(api_site)
    answer = await bob.post(f"/api/v1/uploads/{upload['id']}/parse")
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert (body["state"], body["row_count"]) == ("parsed", 2)
    folder = tmp_path / "storage" / "uploads" / str(workspace_id) / upload["id"]
    assert sorted(p.name for p in folder.iterdir()) == ["original", "parsed.parquet"]
    assert (folder / "parsed.parquet").stat().st_size == body["bytes"]
    assert (folder / "parsed.parquet").read_bytes()[:4] == b"PAR1"
    async with api_site.database.transaction() as connection:
        row = (await connection.execute(select(tables.upload))).one()
    assert (row.state, row.row_count, row.parsed_bytes) == ("parsed", 2, body["bytes"])
    assert row.columns == [
        {"name": "id", "type": "integer"},
        {"name": "name", "type": "text"},
        {"name": "amount", "type": "float"},
    ]
    (parsed,) = [
        e for e in await events(api_site, "object.details_changed") if len(e.details["fields"]) > 1
    ]
    assert parsed.details == {"fields": ["state", "columns", "row_count"]}


@pytest.mark.req("FR-PREP-002")
async def test_a_second_parse_with_other_overrides_replaces_the_parquet_file(
    api_site: ApiSite, launcher_client: FakeLauncher, tmp_path: Path
) -> None:
    bob, workspace_id, upload = await completed(api_site)
    first = await bob.post(f"/api/v1/uploads/{upload['id']}/parse")
    second = await bob.post(
        f"/api/v1/uploads/{upload['id']}/parse", json={"column_types": {"id": "text"}}
    )
    assert second.status_code == 200
    assert first.json()["columns"][0]["type"] == "integer"
    assert second.json()["columns"][0]["type"] == "text"
    folder = tmp_path / "storage" / "uploads" / str(workspace_id) / upload["id"]
    assert (folder / "parsed.parquet").stat().st_size == second.json()["bytes"]


@pytest.mark.req("FR-PREP-001", "FR-PREP-003")
async def test_an_excel_choice_reaches_the_parser_and_names_its_sheets(
    api_site: ApiSite, launcher_client: FakeLauncher
) -> None:
    bob, _, upload = await completed(api_site, sales_workbook(), "sales.xlsx")
    first = await bob.post(f"/api/v1/uploads/{upload['id']}/inspect")
    chosen = await bob.post(f"/api/v1/uploads/{upload['id']}/inspect", json={"table": "Sales"})
    missing = await bob.post(f"/api/v1/uploads/{upload['id']}/inspect", json={"sheet": "Nope"})
    assert [s["name"] for s in first.json()["detected"]["sheets"]] == ["Report", "Other"]
    assert [c["name"] for c in chosen.json()["columns"]] == ["sku", "qty", "day"]
    assert missing.status_code == 422
    (problem,) = missing.json()["errors"]
    assert (problem["path"], problem["code"]) == ("/file/columns/sheet", "not_found")


@pytest.mark.req("FR-PREP-002")
async def test_a_parse_error_gives_the_row_and_the_column_and_nothing_is_kept(
    api_site: ApiSite, launcher_client: FakeLauncher, tmp_path: Path
) -> None:
    bob, workspace_id, upload = await completed(api_site)
    answer = await bob.post(
        f"/api/v1/uploads/{upload['id']}/parse", json={"column_types": {"name": "integer"}}
    )
    assert answer.status_code == 422
    (problem,) = answer.json()["errors"]
    assert problem["path"] == "/file/rows/2/columns/name"
    assert problem["code"] == "invalid_value"
    assert "ana" not in answer.text
    folder = tmp_path / "storage" / "uploads" / str(workspace_id) / upload["id"]
    assert sorted(p.name for p in folder.iterdir()) == ["original"]
    async with api_site.database.transaction() as connection:
        assert (await connection.execute(select(tables.upload.c.state))).scalar_one() == "complete"


@pytest.mark.req("FR-PREP-001")
async def test_an_upload_not_yet_complete_cannot_be_inspected(
    api_site: ApiSite, launcher_client: FakeLauncher
) -> None:
    workspace_id, _ = await team(api_site)
    async with await api_site.session("bob") as bob:
        upload = (await declare(bob, workspace_id, 10)).json()
        answer = await bob.post(f"/api/v1/uploads/{upload['id']}/inspect")
    assert answer.status_code == 409
    assert launcher_client.created == []


# --- Criterion 3: hostile files and limits, as the user sees them --------------------------


@pytest.mark.req("NFR-SEC-009")
async def test_a_zip_bomb_is_refused_with_a_clear_error_and_the_service_goes_on(
    api_site: ApiSite, launcher_client: FakeLauncher
) -> None:
    bomb = rewritten_zip(sales_workbook(), {}, {"xl/worksheets/sheet9.xml": b"0" * (300 * 1024**2)})
    bob, _, upload = await completed(api_site, bomb, "sales.xlsx")
    answer = await bob.post(f"/api/v1/uploads/{upload['id']}/parse")
    after = await bob.post(f"/api/v1/uploads/{upload['id']}/inspect")
    assert answer.status_code == 422
    assert answer.json()["errors"][0]["code"] == "archive_too_large"
    assert after.status_code == 422
    # The service answers the next request as before.
    assert after.json()["errors"][0]["code"] == "archive_too_large"


@pytest.mark.req("NFR-SEC-009")
async def test_an_xml_entity_bomb_is_refused_with_a_clear_error(
    api_site: ApiSite, launcher_client: FakeLauncher
) -> None:
    bomb = rewritten_zip(
        sales_workbook(),
        {
            "xl/workbook.xml": (
                b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><workbook>&a;</workbook>'
            )
        },
    )
    bob, _, upload = await completed(api_site, bomb, "sales.xlsx")
    answer = await bob.post(f"/api/v1/uploads/{upload['id']}/inspect")
    assert answer.status_code == 422
    assert answer.json()["errors"][0]["code"] == "unsafe_xml"


@pytest.mark.req("NFR-SEC-009")
@pytest.mark.parametrize("limit", ["time_limit", "resource_limit"])
async def test_a_sandbox_stopped_at_its_limit_gives_the_user_a_clear_error(
    api_site: ApiSite, launcher_client: FakeLauncher, limit: str
) -> None:
    bob, _, upload = await completed(api_site)
    launcher_client.limit = limit
    answer = await bob.post(f"/api/v1/uploads/{upload['id']}/parse")
    launcher_client.limit = None
    later = await bob.post(f"/api/v1/uploads/{upload['id']}/parse")
    assert answer.status_code == 422
    assert answer.json()["errors"] == [
        {
            "path": "/file",
            "code": "parse_limit",
            "message": "The file is larger or more complex than the parser allows.",
        }
    ]
    assert later.status_code == 200
    stopped = await events(api_site, "sandbox.stopped")
    assert [e.details["reason"] for e in stopped][:1] == [limit]
    assert {e.details["kind"] for e in stopped} == {"parser"}


@pytest.mark.req("NFR-SEC-009")
async def test_a_crashed_parser_and_an_unreachable_launcher_are_told_apart(
    api_site: ApiSite, launcher_client: FakeLauncher
) -> None:
    bob, _, upload = await completed(api_site)
    launcher_client.crash = True
    crashed = await bob.post(f"/api/v1/uploads/{upload['id']}/inspect")
    launcher_client.crash = False
    launcher_client.down = True
    down = await bob.post(f"/api/v1/uploads/{upload['id']}/inspect")
    assert crashed.status_code == 422
    assert crashed.json()["errors"][0]["code"] == "parse_failed"
    assert down.status_code == 503


def write_report(content: str | bytes) -> Any:
    def tamper(output: Path) -> None:
        data = content.encode() if isinstance(content, str) else content
        (output / "report.json").write_bytes(data)

    return tamper


@pytest.mark.req("NFR-SEC-009")
@pytest.mark.parametrize(
    "report",
    [
        "not json",
        "[]",
        '{"ok": true, "unknown": 1}',
        '{"ok": true, "columns": [{"name": "a", "type": "money"}]}',
        '{"ok": false, "error": {"code": "<script>", "detail": "x"}}',
        '{"ok": true, "rows": [[1]] }' + " " * (9 * 1024 * 1024),
        '{"ok": true, "columns": [' + ",".join(['{"name":"a","type":"text"}'] * 5000) + "]}",
    ],
)
async def test_a_hostile_report_is_refused_as_data(
    api_site: ApiSite, launcher_client: FakeLauncher, report: str
) -> None:
    bob, _, upload = await completed(api_site)
    launcher_client.tamper = write_report(report)
    answer = await bob.post(f"/api/v1/uploads/{upload['id']}/inspect")
    assert answer.status_code == 422
    assert answer.json()["errors"][0]["code"] == "parse_failed"


@pytest.mark.req("NFR-SEC-009")
@pytest.mark.parametrize("kind", ["not parquet", "link", "empty", "huge name"])
async def test_a_parquet_file_that_is_not_one_is_never_kept(
    api_site: ApiSite, launcher_client: FakeLauncher, tmp_path: Path, kind: str
) -> None:
    good = json.dumps(
        {
            "ok": True,
            "mode": "parse",
            "detected": {},
            "columns": [{"name": "a", "type": "text"}],
            "rows": [],
            "rows_scanned": 1,
            "row_count": 1,
        }
    )

    def tamper(output: Path) -> None:
        (output / "report.json").write_text(good)
        target = output / "parsed.parquet"
        if kind == "not parquet":
            target.write_bytes(b"MZ not a parquet file at all")
        elif kind == "link":
            target.symlink_to("/etc/passwd")
        elif kind == "empty":
            target.write_bytes(b"")

    launcher_client.tamper = tamper
    bob, workspace_id, upload = await completed(api_site)
    answer = await bob.post(f"/api/v1/uploads/{upload['id']}/parse")
    assert answer.status_code == 422
    folder = tmp_path / "storage" / "uploads" / str(workspace_id) / upload["id"]
    assert sorted(p.name for p in folder.iterdir()) == ["original"]


# --- Criterion 4: the API process never opens the raw file with a parser --------------------

PARSER_LIBRARIES = {
    "pyarrow",
    "pandas",
    "polars",
    "openpyxl",
    "python_calamine",
    "duckdb",
    "defusedxml",
    "csv",
}


@pytest.mark.req("NFR-SEC-009")
def test_no_module_of_the_api_service_imports_a_file_parser() -> None:
    root = Path(__file__).resolve().parents[2] / "services/api/datalab_api"
    offenders: list[str] = []
    for path in root.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            offenders += [
                f"{path.name}: {name}" for name in names if name.split(".")[0] in PARSER_LIBRARIES
            ]
    assert offenders == []


@pytest.mark.req("NFR-SEC-009")
async def test_the_raw_file_is_only_ever_linked_for_the_sandbox_never_read_by_the_service(
    api_site: ApiSite, launcher_client: FakeLauncher, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[str] = []
    real = Path.open

    def watching(self: Path, *args: Any, **kwargs: Any) -> Any:
        if self.name == "original":
            opened.append(str(self))
        return real(self, *args, **kwargs)

    bob, _, upload = await completed(api_site)
    monkeypatch.setattr(Path, "open", watching)
    assert (await bob.post(f"/api/v1/uploads/{upload['id']}/parse")).status_code == 200
    # The real parser, a process of its own, reads the file; this process opens none of them.
    assert [p for p in opened if "/in-" not in p] == []


# --- Criterion 6: replacing a file --------------------------------------------------------


async def parsed(
    client: httpx.AsyncClient, workspace_id: uuid.UUID, content: bytes, name: str = "d.csv"
) -> str:
    upload = await upload_file(client, workspace_id, content, name)
    answer = await client.post(f"/api/v1/uploads/{upload['id']}/parse")
    assert answer.status_code == 200, answer.text
    return str(upload["id"])


@pytest.mark.req("FR-PREP-010")
async def test_a_file_with_the_same_structure_replaces_the_source(
    api_site: ApiSite, launcher_client: FakeLauncher
) -> None:
    workspace_id, _ = await team(api_site)
    async with await api_site.session("bob") as bob:
        old = await parsed(bob, workspace_id, CSV)
        new = await parsed(bob, workspace_id, csv_bytes("id;name;amount\n9;zed;0.5\n"))
        answer = await bob.post(f"/api/v1/uploads/{new}/replace", json={"replaces": old})
        again = await bob.post(f"/api/v1/uploads/{new}/replace", json={"replaces": old})
    assert answer.status_code == 200, answer.text
    assert answer.json() == {"source_id": new, "replaced_id": old}
    assert again.status_code == 409
    async with api_site.database.transaction() as connection:
        found = (
            await connection.execute(select(tables.upload.c.id, tables.upload.c.replaced_by))
        ).all()
    assert {str(row.id): row.replaced_by and str(row.replaced_by) for row in found} == {
        old: new,
        new: None,
    }
    (event,) = [
        e
        for e in await events(api_site, "object.details_changed")
        if e.details["fields"] == ["source"]
    ]
    assert str(event.object_id) == new


@pytest.mark.req("FR-PREP-010")
@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("id;name\n1;a\n", [("/columns/amount", "column_removed")]),
        ("id;name;amount;more\n1;a;1.5;x\n", [("/columns/more", "column_added")]),
        ("id;name;amount\n1;a;text\n", [("/columns/amount", "column_type_changed")]),
        ("name;id;amount\na;1;1.5\n", [("/columns", "column_order_changed")]),
        (
            "key;label;amount\n1;a;1.5\n",
            [
                ("/columns/id", "column_removed"),
                ("/columns/name", "column_removed"),
                ("/columns/key", "column_added"),
                ("/columns/label", "column_added"),
            ],
        ),
    ],
)
async def test_a_file_of_another_structure_is_refused_with_the_differences_listed(
    api_site: ApiSite, launcher_client: FakeLauncher, content: str, expected: list[tuple[str, str]]
) -> None:
    workspace_id, _ = await team(api_site)
    async with await api_site.session("bob") as bob:
        old = await parsed(bob, workspace_id, CSV)
        new = await parsed(bob, workspace_id, csv_bytes(content))
        answer = await bob.post(f"/api/v1/uploads/{new}/replace", json={"replaces": old})
    assert answer.status_code == 422
    assert [(p["path"], p["code"]) for p in answer.json()["errors"]] == expected
    async with api_site.database.transaction() as connection:
        rows = (await connection.execute(select(tables.upload.c.replaced_by))).scalars().all()
    assert rows == [None, None]


@pytest.mark.req("FR-PREP-010")
async def test_only_a_parsed_upload_of_the_same_uploader_and_workspace_can_replace(
    api_site: ApiSite, launcher_client: FakeLauncher
) -> None:
    workspace_id, _ = await team(api_site)
    async with await api_site.session("ada") as ada:
        theirs = await parsed(ada, workspace_id, CSV)
    async with await api_site.session("bob") as bob:
        mine = await parsed(bob, workspace_id, CSV)
        unparsed = (await upload_file(bob, workspace_id, CSV))["id"]
        other_people = await bob.post(f"/api/v1/uploads/{mine}/replace", json={"replaces": theirs})
        not_parsed = await bob.post(f"/api/v1/uploads/{unparsed}/replace", json={"replaces": mine})
        itself = await bob.post(f"/api/v1/uploads/{mine}/replace", json={"replaces": mine})
        unknown = await bob.post(
            f"/api/v1/uploads/{mine}/replace", json={"replaces": str(uuid.uuid4())}
        )
    assert other_people.status_code == 404
    assert not_parsed.status_code == 409
    assert (itself.status_code, unknown.status_code) == (404, 404)


@pytest.mark.req("FR-PREP-010")
async def test_a_source_that_replaced_or_was_replaced_is_not_parsed_again(
    api_site: ApiSite, launcher_client: FakeLauncher
) -> None:
    workspace_id, _ = await team(api_site)
    async with await api_site.session("bob") as bob:
        old = await parsed(bob, workspace_id, CSV)
        new = await parsed(bob, workspace_id, CSV)
        assert (
            await bob.post(f"/api/v1/uploads/{new}/replace", json={"replaces": old})
        ).status_code == 200
        calls = len(launcher_client.created)
        for upload in (old, new):
            answer = await bob.post(f"/api/v1/uploads/{upload}/parse")
            assert answer.status_code == 409, answer.text
        # Looking is still allowed.
        assert (await bob.post(f"/api/v1/uploads/{new}/inspect")).status_code == 200
    assert len(launcher_client.created) == calls + 1


@pytest.mark.req("FR-PREP-001")
async def test_two_completions_at_once_join_the_file_once(
    api_site: ApiSite, small_parts: None
) -> None:
    import asyncio

    workspace_id, _ = await team(api_site)
    content = CSV * 8
    async with await api_site.session("bob") as bob:
        upload = (await declare(bob, workspace_id, len(content))).json()
        await send(bob, upload, content)
        first, second = await asyncio.gather(
            bob.post(f"/api/v1/uploads/{upload['id']}/complete"),
            bob.post(f"/api/v1/uploads/{upload['id']}/complete"),
        )
    assert (first.status_code, second.status_code) == (200, 200)
    assert len(await events(api_site, "object.details_changed")) == 1


@pytest.mark.req("FR-PREP-010")
async def test_replace_waits_for_the_rows_it_locks_so_that_two_cannot_interleave(
    api_site: ApiSite, launcher_client: FakeLauncher
) -> None:
    """Another replacement of the same source commits while this one waits: this one, which reads
    after it has the lock, sees it and is refused. Without the lock it checked first and would
    overwrite the other."""
    import asyncio

    from datalab_api.authz import service as authz

    workspace_id, _ = await team(api_site)
    async with await api_site.session("bob") as bob:
        old = await parsed(bob, workspace_id, CSV)
        new = await parsed(bob, workspace_id, CSV)
        rival = await parsed(bob, workspace_id, CSV)
        async with api_site.database.transaction() as holder:
            await authz.scope_system(holder)
            await holder.execute(
                select(tables.upload.c.id)
                .where(tables.upload.c.id == uuid.UUID(old))
                .with_for_update()
            )
            task = asyncio.create_task(
                bob.post(f"/api/v1/uploads/{new}/replace", json={"replaces": old})
            )
            await asyncio.sleep(0.5)
            assert not task.done()
            await holder.execute(
                tables.upload.update()
                .where(tables.upload.c.id == uuid.UUID(old))
                .values(replaced_by=uuid.UUID(rival))
            )
        answer = await task
    assert answer.status_code == 409
    async with api_site.database.transaction() as connection:
        found = (
            await connection.execute(
                select(tables.upload.c.replaced_by).where(tables.upload.c.id == uuid.UUID(old))
            )
        ).scalar_one()
    assert str(found) == rival


@pytest.mark.req("FR-PREP-001")
async def test_a_part_that_is_still_streaming_holds_no_lock_and_no_connection(
    api_site: ApiSite, small_parts: None
) -> None:
    import asyncio
    from collections.abc import AsyncIterator

    workspace_id, _ = await team(api_site)
    content = CSV * 8
    async with await api_site.session("bob") as bob:
        upload = (await declare(bob, workspace_id, len(content))).json()
        release = asyncio.Event()
        url = f"/api/v1/uploads/{upload['id']}"
        headers = {"Content-Type": "application/octet-stream"}

        async def slow() -> AsyncIterator[bytes]:
            yield content[:10]
            await release.wait()
            yield content[10:64]

        first = asyncio.create_task(
            bob.put(f"{url}/parts/1", content=slow(), headers={**headers, "Content-Length": "64"})
        )
        await asyncio.sleep(0.3)
        # Another part, and the upload's own row, are free while the first is in flight.
        second = await bob.put(f"{url}/parts/2", content=content[64:128], headers=headers)
        assert second.status_code == 204
        async with api_site.database.transaction() as connection:
            await connection.execute(
                select(tables.upload.c.id)
                .where(tables.upload.c.id == uuid.UUID(upload["id"]))
                .with_for_update(nowait=True)
            )
        assert not first.done()
        release.set()
        assert (await first).status_code == 204


@pytest.mark.req("FR-PREP-001")
async def test_a_part_that_arrives_after_the_join_is_dropped_and_a_removed_one_is_missing(
    api_site: ApiSite, small_parts: None, tmp_path: Path
) -> None:
    workspace_id, _ = await team(api_site)
    content = CSV * 8
    async with await api_site.session("bob") as bob:
        upload = await upload_file(bob, workspace_id, content)
        late = await bob.put(
            f"/api/v1/uploads/{upload['id']}/parts/1",
            content=content[:64],
            headers={"Content-Type": "application/octet-stream"},
        )
    assert late.status_code == 409
    folder = tmp_path / "storage" / "uploads" / str(workspace_id) / upload["id"]
    assert sorted(p.name for p in folder.iterdir()) == ["original"]
