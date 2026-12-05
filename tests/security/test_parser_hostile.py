# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hostile files: a zip bomb, an XML entity bomb, a workbook with external links, macros, and files
that exceed the parser's limits are stopped with a named error and no crash (WP-M2-03, acceptance
criterion 3; NFR-SEC-009). The sandbox's own limits, which stop what these checks do not,
are tested in tests/security/test_parser_sandbox.py."""

import importlib.util
import socket
import sys
import threading
import zipfile
from pathlib import Path
from typing import Any

import pytest


def _support() -> Any:
    name = "datalab_parser_support"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(
            name, Path(__file__).with_name("parser_support.py")
        )
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


support = _support()
csv_bytes = support.csv_bytes
rewritten_zip = support.rewritten_zip
run_parser = support.run_parser
sales_workbook = support.sales_workbook


def archive_with(entries: dict[str, bytes]) -> bytes:
    import io

    sink = io.BytesIO()
    with zipfile.ZipFile(sink, "w", zipfile.ZIP_DEFLATED) as target:
        for name, data in entries.items():
            target.writestr(name, data)
    return sink.getvalue()


@pytest.mark.req("NFR-SEC-009")
def test_a_workbook_that_decompresses_beyond_the_total_limit_is_refused(tmp_path: Path) -> None:
    # 300 MiB of zeros are about 300 KB compressed.
    base = sales_workbook()
    bomb = rewritten_zip(base, {}, {"xl/worksheets/sheet9.xml": b"0" * (300 * 1024 * 1024)})
    assert len(bomb) < 2 * 1024 * 1024
    result = run_parser(tmp_path, bomb)
    assert not result.ok
    assert result.error["code"] == "archive_too_large"
    assert result.table is None


@pytest.mark.req("NFR-SEC-009")
def test_a_workbook_part_that_is_far_denser_than_real_data_is_refused(tmp_path: Path) -> None:
    base = sales_workbook()
    dense = rewritten_zip(base, {}, {"xl/worksheets/sheet9.xml": b"0" * (20 * 1024 * 1024)})
    result = run_parser(tmp_path, dense)
    assert result.error["code"] == "archive_too_dense"


@pytest.mark.req("NFR-SEC-009")
def test_an_archive_with_too_many_entries_is_refused(tmp_path: Path) -> None:
    base = sales_workbook()
    many = rewritten_zip(base, {}, {f"xl/extra/{i}.txt": b"x" for i in range(5000)})
    assert run_parser(tmp_path, many).error["code"] == "archive_too_large"


@pytest.mark.req("NFR-SEC-009")
def test_an_archive_nested_in_a_workbook_is_never_opened(tmp_path: Path) -> None:
    inner = archive_with({"a.txt": b"0" * (50 * 1024 * 1024)})
    nested = rewritten_zip(sales_workbook(), {}, {"xl/embeddings/oleObject1.bin": inner})
    result = run_parser(tmp_path, nested)
    assert result.ok
    assert {"code": "embedded_objects_dropped", "count": 1} in result.report["warnings"]


ENTITY_BOMB = (
    b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol">'
    b'<!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">'
    b'<!ENTITY lol3 "&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;">]>'
    b"<workbook>&lol3;</workbook>"
)


@pytest.mark.req("NFR-SEC-009")
@pytest.mark.parametrize(
    "part", ["xl/workbook.xml", "xl/worksheets/sheet1.xml", "docProps/app.xml"]
)
def test_an_xml_entity_bomb_in_any_part_is_refused_before_it_is_read(
    tmp_path: Path, part: str
) -> None:
    result = run_parser(tmp_path, rewritten_zip(sales_workbook(), {part: ENTITY_BOMB}))
    assert not result.ok
    assert result.error["code"] == "unsafe_xml"


@pytest.mark.req("NFR-SEC-009")
def test_a_workbook_with_external_links_is_read_without_following_them(tmp_path: Path) -> None:
    connections: list[bytes] = []
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(5)
    port = listener.getsockname()[1]

    def accept() -> None:
        while True:
            try:
                client, _ = listener.accept()
            except OSError:
                return
            connections.append(client.recv(100))
            client.close()

    threading.Thread(target=accept, daemon=True).start()
    link = (
        b'<?xml version="1.0"?><externalLink xmlns="http://schemas.openxmlformats.org/'
        b'spreadsheetml/2006/main"><externalBook/></externalLink>'
    )
    rels = (
        '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/'
        '2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
        'officeDocument/2006/relationships/externalLinkPath" '
        f'Target="http://127.0.0.1:{port}/x.xlsx" '
        'TargetMode="External"/></Relationships>'
    ).encode()
    book = rewritten_zip(
        sales_workbook(),
        {},
        {
            "xl/externalLinks/externalLink1.xml": link,
            "xl/externalLinks/_rels/externalLink1.xml.rels": rels,
        },
    )
    try:
        result = run_parser(tmp_path, book)
    finally:
        listener.close()
    assert result.ok, result.report
    assert {"code": "external_links_dropped", "count": 2} in result.report["warnings"]
    assert connections == []
    assert result.table is not None


@pytest.mark.req("NFR-SEC-009")
def test_macros_are_dropped_and_reported_never_run(tmp_path: Path) -> None:
    book = rewritten_zip(sales_workbook(), {}, {"xl/vbaProject.bin": b"\xd0\xcf\x11\xe0 macro"})
    result = run_parser(tmp_path, book)
    assert result.ok
    assert {"code": "macros_dropped", "count": 1} in result.report["warnings"]


@pytest.mark.req("NFR-SEC-009")
def test_a_formula_is_never_evaluated_and_an_error_value_is_reported(tmp_path: Path) -> None:
    import io

    import openpyxl  # type: ignore[import-untyped]  # openpyxl ships no type stubs

    book = openpyxl.Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.append(["a", "b"])
    sheet.append([1, "=1/0"])
    sheet["B3"] = "#DIV/0!"
    sheet["A3"] = 2
    sink = io.BytesIO()
    book.save(sink)
    result = run_parser(tmp_path, sink.getvalue())
    assert result.ok
    # Excel stored no value for the formula (it was never calculated), so the cell is empty; the
    # error text that a calculation left is kept and reported, not hidden.
    assert result.table is not None
    assert result.table.column("b").to_pylist() == [None, "#DIV/0!"]
    assert any(w["code"] == "error_cells" for w in result.report["warnings"])


@pytest.mark.req("NFR-SEC-009")
def test_a_file_with_more_columns_than_the_limit_is_refused(tmp_path: Path) -> None:
    header = ",".join(f"c{i}" for i in range(5000))
    result = run_parser(tmp_path, csv_bytes(header + "\n" + ",".join("1" for _ in range(5000))))
    assert result.error["code"] == "too_many_columns"


@pytest.mark.req("NFR-SEC-009")
def test_a_cell_larger_than_the_limit_is_refused_with_its_row(tmp_path: Path) -> None:
    content = csv_bytes("a,b\n1,2\n" + "3," + "x" * (2 * 1024 * 1024) + "\n")
    result = run_parser(tmp_path, content)
    assert not result.ok
    assert result.error["code"] == "invalid_csv"
    assert result.error["row"] == 3


@pytest.mark.req("NFR-SEC-009")
def test_bytes_that_are_not_valid_in_the_encoding_after_the_sample_name_their_row(
    tmp_path: Path,
) -> None:
    lines = "".join(f"{i},line\n" for i in range(200_000))
    content = csv_bytes("a,b\n" + lines) + b"9,\xff\xfe\n"
    result = run_parser(tmp_path, content)
    assert not result.ok
    assert result.error["code"] == "invalid_encoding"
    assert result.error["row"] > 100_000


@pytest.mark.req("NFR-SEC-009")
def test_deeply_nested_json_is_refused_not_a_crash(tmp_path: Path) -> None:
    content = b'{"a": ' + b"[" * 200_000 + b"]" * 200_000 + b"}\n"
    result = run_parser(tmp_path, content)
    assert not result.ok
    assert result.error["code"] in {"invalid_json", "parse_failed"}
    assert result.error["code"] == "invalid_json"


@pytest.mark.req("NFR-SEC-009")
def test_a_truncated_or_invalid_json_array_names_its_record(tmp_path: Path) -> None:
    result = run_parser(tmp_path, b'[{"a": 1}, {"a": 2}, {"a": ')
    assert not result.ok
    assert result.error["code"] == "invalid_json"
    assert result.error["row"] == 3


@pytest.mark.req("NFR-SEC-009")
def test_nan_and_non_object_json_records_are_refused(tmp_path: Path) -> None:
    assert run_parser(tmp_path / "1", b'{"a": NaN}\n').error["code"] == "invalid_json"
    assert run_parser(tmp_path / "2", b'[{"a": 1}, 5]').error["code"] == "invalid_json"


@pytest.mark.req("NFR-SEC-009")
def test_a_job_that_is_not_valid_is_refused_without_reading_the_file(tmp_path: Path) -> None:
    import json
    import os
    import subprocess
    import sys

    output = tmp_path / "out"
    output.mkdir()
    (tmp_path / "original").write_bytes(b"a\n1\n")
    for number, raw in enumerate(['{"mode": "delete"}', "[1]", "nope", '{"mode":"parse","x":1}']):
        done = subprocess.run(  # noqa: S603 - the repository's own parser
            [sys.executable, "-I", "-c", support.LAUNCH, str(support.PARSER)],
            env={
                "DL_PARSE_INPUT": str(tmp_path / "original"),
                "DL_PARSE_OUTPUT": str(output),
                "DL_PARSE_JOB": raw,
                "PATH": os.environ.get("PATH", ""),
            },
            capture_output=True,
            check=False,
        )
        assert done.returncode == 0
        report = json.loads((output / "report.json").read_text())
        assert report["ok"] is False, (number, raw)
        assert report["error"]["code"] in {"invalid_job", "invalid_option"}
