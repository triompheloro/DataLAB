# SPDX-License-Identifier: AGPL-3.0-or-later
"""The parser on every supported format and every override (WP-M2-03, acceptance criteria 1 and 2;
FR-PREP-001, FR-PREP-002, FR-PREP-003). The parser runs as a separate process on files built
here; the same parser runs in the real sandbox in tests/security/test_parser_sandbox.py."""

import datetime
import importlib.util
import io
import json
import sys
import zipfile
from pathlib import Path
from typing import Any

import pyarrow as pa  # type: ignore[import-untyped]  # pyarrow ships no type stubs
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
FIXTURES = support.FIXTURES
csv_bytes = support.csv_bytes
parquet_bytes = support.parquet_bytes
run_parser = support.run_parser
run_parser_on = support.run_parser_on
sales_workbook = support.sales_workbook


# --- Criterion 1: each format to correct Parquet -------------------------------------------


@pytest.mark.req("FR-PREP-001", "FR-PREP-002")
def test_a_comma_csv_is_parsed_with_its_types(tmp_path: Path) -> None:
    text = "id,name,price,when,ok\n1,Ana,1.5,2024-01-02,true\n2,Bob,2,2024-02-03 04:05:06,false\n"
    result = run_parser(tmp_path, csv_bytes(text))
    assert result.ok
    assert result.report["detected"] == {
        "format": "csv",
        "encoding": "utf-8",
        "delimiter": ",",
        "quote": '"',
        "header_row": 1,
    }
    assert result.types() == {
        "id": "integer",
        "name": "text",
        "price": "float",
        "when": "datetime",
        "ok": "boolean",
    }
    assert result.table is not None
    assert result.table.schema.types == [
        pa.int64(),
        pa.string(),
        pa.float64(),
        pa.timestamp("us"),
        pa.bool_(),
    ]
    assert result.table.to_pylist()[1] == {
        "id": 2,
        "name": "Bob",
        "price": 2.0,
        "when": datetime.datetime(2024, 2, 3, 4, 5, 6),
        "ok": False,
    }
    assert result.report["row_count"] == 2


@pytest.mark.req("FR-PREP-001", "FR-PREP-002")
def test_a_utf16_csv_is_detected_and_read(tmp_path: Path) -> None:
    text = "ville,habitants\nZürich,420000\nGenève,203000\n"
    result = run_parser(tmp_path, b"\xff\xfe" + text.encode("utf-16-le"))
    assert result.ok
    assert result.report["detected"]["encoding"] == "utf-16"
    assert result.table is not None
    assert result.table.column("ville").to_pylist() == ["Zürich", "Genève"]
    assert result.types()["habitants"] == "integer"


@pytest.mark.req("FR-PREP-001", "FR-PREP-002")
def test_a_utf16_file_without_a_mark_is_detected_by_its_zero_bytes(tmp_path: Path) -> None:
    result = run_parser(tmp_path, "a,b\nx,1\ny,2\n".encode("utf-16-be"))
    assert result.ok
    assert result.report["detected"]["encoding"] == "utf-16-be"
    assert result.table is not None
    assert result.table.num_rows == 2


@pytest.mark.req("FR-PREP-002")
def test_a_semicolon_file_with_quotes_is_split_on_the_right_delimiter(tmp_path: Path) -> None:
    text = 'ref;comment;amount\nA1;"one; two";10\nA2;"say ""hi""\nsecond line";20\n'
    result = run_parser(tmp_path, csv_bytes(text))
    assert result.ok
    assert result.report["detected"]["delimiter"] == ";"
    assert result.table is not None
    assert result.table.column("comment").to_pylist() == ["one; two", 'say "hi"\nsecond line']
    assert result.table.column("amount").to_pylist() == [10, 20]


@pytest.mark.req("FR-PREP-002")
def test_a_latin1_file_is_read_as_windows_1252(tmp_path: Path) -> None:
    result = run_parser(tmp_path, csv_bytes("nom,prix\ncafé,3\nthé,4\n", "windows-1252"))
    assert result.report["detected"]["encoding"] == "windows-1252"
    assert result.table is not None
    assert result.table.column("nom").to_pylist() == ["café", "thé"]


@pytest.mark.req("FR-PREP-001", "FR-PREP-002")
def test_a_tsv_file_is_detected_as_tab_separated(tmp_path: Path) -> None:
    result = run_parser(tmp_path, csv_bytes("a\tb\n1\t2\n3\t4\n"))
    assert result.report["detected"]["format"] == "tsv"
    assert result.report["detected"]["delimiter"] == "\t"
    assert result.table is not None
    assert result.table.column("b").to_pylist() == [2, 4]


@pytest.mark.req("FR-PREP-002")
def test_a_leading_zero_is_text_so_an_identifier_keeps_its_zeros(tmp_path: Path) -> None:
    result = run_parser(tmp_path, csv_bytes("code,n\n007,1\n010,2\n"))
    assert result.types() == {"code": "text", "n": "integer"}
    assert result.table is not None
    assert result.table.column("code").to_pylist() == ["007", "010"]


@pytest.mark.req("FR-PREP-002")
def test_a_whole_number_too_long_for_a_float_stays_text_never_rounded(tmp_path: Path) -> None:
    big = "123456789012345678901234"
    result = run_parser(tmp_path, csv_bytes(f"n\n{big}\n1\n"))
    assert result.types() == {"n": "text"}
    assert result.table is not None
    assert result.table.column("n").to_pylist() == [big, "1"]


@pytest.mark.req("FR-PREP-001")
def test_json_lines_and_json_array_give_the_same_table(tmp_path: Path) -> None:
    records = [{"a": 1, "b": "x", "c": None}, {"a": 2, "b": "y", "d": 1.5}]
    lines = "\n".join(json.dumps(r) for r in records) + "\n"
    by_lines = run_parser(tmp_path / "l", csv_bytes(lines))
    by_array = run_parser(tmp_path / "a", csv_bytes(json.dumps(records, indent=1)))
    assert by_lines.report["detected"]["layout"] == "lines"
    assert by_array.report["detected"]["layout"] == "array"
    for result in (by_lines, by_array):
        assert result.ok, result.report
        assert result.types() == {"a": "integer", "b": "text", "c": "text", "d": "float"}
        assert result.table is not None
        assert result.table.to_pylist() == [
            {"a": 1, "b": "x", "c": None, "d": None},
            {"a": 2, "b": "y", "c": None, "d": 1.5},
        ]


@pytest.mark.req("FR-PREP-001")
def test_nested_json_values_become_text_and_the_report_says_so(tmp_path: Path) -> None:
    result = run_parser(tmp_path, csv_bytes('{"a": {"x": 1}, "b": [1, 2]}\n'))
    assert result.table is not None
    assert result.table.column("a").to_pylist() == ['{"x": 1}']
    assert {"code": "nested_values_as_text"} in result.report["warnings"]


@pytest.mark.req("FR-PREP-001")
def test_a_parquet_file_is_read_and_written_again_with_the_platform_types(tmp_path: Path) -> None:
    source = pa.table(
        {
            "i": pa.array([1, 2], pa.int32()),
            "f": pa.array([0.5, None], pa.float32()),
            "d": pa.array([datetime.date(2024, 1, 1), None], pa.date32()),
            "s": ["x", "y"],
        }
    )
    result = run_parser(tmp_path, parquet_bytes(source))
    assert result.report["detected"] == {"format": "parquet"}
    assert result.types() == {"i": "integer", "f": "float", "d": "date", "s": "text"}
    assert result.table is not None
    assert result.table.schema.types == [pa.int64(), pa.float64(), pa.date32(), pa.string()]
    assert result.table.column("f").to_pylist() == [0.5, None]


@pytest.mark.req("FR-PREP-001")
def test_a_parquet_column_of_an_unsupported_type_is_refused_by_name(tmp_path: Path) -> None:
    source = pa.table({"amount": pa.array([1], pa.decimal128(10, 2))})
    result = run_parser(tmp_path, parquet_bytes(source))
    assert not result.ok
    assert result.error["code"] == "unsupported_type"
    assert result.error["column"] == "amount"


@pytest.mark.req("FR-PREP-001", "FR-PREP-003")
def test_an_xlsx_with_several_sheets_reads_the_first_by_default(tmp_path: Path) -> None:
    result = run_parser(tmp_path, sales_workbook())
    assert result.ok, result.report
    detected = result.report["detected"]
    assert detected["format"] == "excel"
    assert [s["name"] for s in detected["sheets"]] == ["Report", "Other"]
    assert detected["tables"] == [{"name": "Sales", "sheet": "Report", "range": "B2:D4"}]
    assert detected["sheet"] == "Report"
    assert detected["range"] == "A1:D4"


@pytest.mark.req("FR-PREP-003")
def test_an_excel_sheet_is_chosen_by_name(tmp_path: Path) -> None:
    result = run_parser(tmp_path, sales_workbook(), {"sheet": "Other"})
    assert result.ok
    assert result.table is not None
    assert result.table.to_pylist() == [{"k": "one", "v": 1.5}, {"k": "two", "v": 2.5}]
    assert result.types() == {"k": "text", "v": "float"}


@pytest.mark.req("FR-PREP-003")
def test_a_named_table_is_read_with_its_header_and_types(tmp_path: Path) -> None:
    result = run_parser(tmp_path, sales_workbook(), {"table": "Sales"})
    assert result.ok
    assert result.report["detected"]["range"] == "B2:D4"
    assert result.types() == {"sku": "text", "qty": "integer", "day": "date"}
    assert result.table is not None
    assert result.table.to_pylist() == [
        {"sku": "a-1", "qty": 3, "day": datetime.date(2024, 5, 1)},
        {"sku": "b-2", "qty": 4, "day": datetime.date(2024, 5, 2)},
    ]


@pytest.mark.req("FR-PREP-003")
def test_a_cell_range_is_read_with_the_header_row_inside_it(tmp_path: Path) -> None:
    result = run_parser(tmp_path, sales_workbook(), {"sheet": "Report", "range": "B2:C4"})
    assert result.ok
    assert result.types() == {"sku": "text", "qty": "integer"}
    assert result.table is not None
    assert result.table.column("qty").to_pylist() == [3, 4]


@pytest.mark.req("FR-PREP-003")
@pytest.mark.parametrize(
    ("override", "code"),
    [
        ({"sheet": "Nowhere"}, "not_found"),
        ({"table": "Nothing"}, "not_found"),
        ({"range": "not a range"}, "invalid_option"),
        ({"table": "Sales", "range": "A1:B2"}, "invalid_option"),
    ],
)
def test_an_excel_choice_that_does_not_exist_is_refused(
    tmp_path: Path, override: dict[str, object], code: str
) -> None:
    result = run_parser(tmp_path, sales_workbook(), override)
    assert not result.ok
    assert result.error["code"] == code


@pytest.mark.req("FR-PREP-001", "FR-PREP-003")
def test_an_old_binary_xls_is_parsed_and_its_dates_are_dates() -> None:
    import tempfile

    with tempfile.TemporaryDirectory() as folder:
        result = run_parser_on(Path(folder), FIXTURES / "sales.xls")
        assert result.ok, result.report
        assert result.types() == {
            "id": "integer",
            "produit": "text",
            "montant": "float",
            "jour": "date",
        }
        assert result.table is not None
        assert result.table.column("jour").to_pylist() == [
            datetime.date(2024, 1, 2),
            datetime.date(2024, 1, 3),
        ]
        assert [s["name"] for s in result.report["detected"]["sheets"]] == ["Ventes", "Autre"]
    with tempfile.TemporaryDirectory() as folder:
        other = run_parser_on(Path(folder), FIXTURES / "sales.xls", {"sheet": "Autre"})
        assert other.table is not None
        assert other.table.to_pylist() == [{"x": 9}]


@pytest.mark.req("FR-PREP-003")
def test_an_xls_has_no_named_table() -> None:
    import tempfile

    with tempfile.TemporaryDirectory() as folder:
        result = run_parser_on(Path(folder), FIXTURES / "sales.xls", {"table": "T"})
    assert result.error["code"] == "invalid_option"


# --- Criterion 2: detection, and what each override changes --------------------------------


@pytest.mark.req("FR-PREP-002")
def test_inspect_reports_the_detection_and_the_first_rows_and_writes_no_parquet(
    tmp_path: Path,
) -> None:
    rows = "".join(f"{i},n{i}\n" for i in range(50))
    result = run_parser(tmp_path, csv_bytes("id,name\n" + rows), mode="inspect")
    assert result.ok
    assert result.table is None
    assert not (tmp_path / "output" / "parsed.parquet").exists()
    assert result.report["columns"] == [
        {"name": "id", "type": "integer"},
        {"name": "name", "type": "text"},
    ]
    assert len(result.report["rows"]) == 20
    assert result.report["rows"][0] == [0, "n0"]
    assert result.report["row_count"] == 50


@pytest.mark.req("FR-PREP-002")
def test_inspect_reads_a_sample_only_and_says_the_count_is_not_known(tmp_path: Path) -> None:
    rows = "".join(f"{i}\n" for i in range(12_000))
    result = run_parser(tmp_path, csv_bytes("n\n" + rows), mode="inspect")
    assert result.report["row_count"] is None
    assert result.report["rows_scanned"] == 10_000


@pytest.mark.req("FR-PREP-002")
def test_the_delimiter_override_changes_the_parse(tmp_path: Path) -> None:
    content = csv_bytes("a;b,c\n1;2,3\n")
    detected = run_parser(tmp_path / "x", content)
    assert detected.report["detected"]["delimiter"] in {";", ","}
    forced = run_parser(tmp_path / "y", content, {"delimiter": ","})
    assert [c["name"] for c in forced.report["columns"]] == ["a;b", "c"]
    other = run_parser(tmp_path / "z", content, {"delimiter": ";"})
    assert [c["name"] for c in other.report["columns"]] == ["a", "b,c"]


@pytest.mark.req("FR-PREP-002")
def test_the_encoding_override_changes_the_text(tmp_path: Path) -> None:
    content = "nom\nécole\n".encode()
    as_utf8 = run_parser(tmp_path / "a", content)
    as_latin = run_parser(tmp_path / "b", content, {"encoding": "iso-8859-1"})
    assert as_utf8.table is not None and as_latin.table is not None
    assert as_utf8.table.column("nom").to_pylist() == ["école"]
    assert as_latin.table.column("nom").to_pylist() == ["Ã©cole"]


@pytest.mark.req("FR-PREP-002")
def test_the_quote_override_turns_quoting_off_or_changes_the_character(tmp_path: Path) -> None:
    content = csv_bytes("a,b\n'x,y',2\n")
    single = run_parser(tmp_path / "1", content, {"quote": "'"})
    assert single.table is not None
    assert single.table.column("a").to_pylist() == ["x,y"]
    # With no quote character the apostrophes are text and the comma splits the cell.
    none = run_parser(tmp_path / "2", content, {"quote": ""})
    assert not none.ok
    assert none.error["code"] == "ragged_row"
    assert none.error["row"] == 2


@pytest.mark.req("FR-PREP-002")
def test_the_header_override_decides_which_row_names_the_columns(tmp_path: Path) -> None:
    content = csv_bytes("first,second\n1,2\n3,4\n")
    none = run_parser(tmp_path / "1", content, {"header_row": 0})
    assert [c["name"] for c in none.report["columns"]] == ["column_1", "column_2"]
    assert none.report["row_count"] == 3
    # Lines above the header are skipped.
    skipped = run_parser(
        tmp_path / "2", csv_bytes("a report title,\nfirst,second\n1,2\n"), {"header_row": 2}
    )
    assert [c["name"] for c in skipped.report["columns"]] == ["first", "second"]
    assert skipped.report["row_count"] == 1
    detected = run_parser(tmp_path / "3", csv_bytes("1,2\n3,4\n"))
    assert detected.report["detected"]["header_row"] == 0


@pytest.mark.req("FR-PREP-002")
def test_a_column_type_override_changes_the_type_and_a_wrong_one_names_row_and_column(
    tmp_path: Path,
) -> None:
    content = csv_bytes("code,n\n1,5\n2,x\n")
    as_text = run_parser(tmp_path / "1", content, {"column_types": {"code": "text"}})
    assert as_text.types() == {"code": "text", "n": "text"}
    assert as_text.table is not None
    assert as_text.table.column("code").to_pylist() == ["1", "2"]
    bad = run_parser(tmp_path / "2", content, {"column_types": {"n": "integer"}})
    assert not bad.ok
    assert (bad.error["code"], bad.error["row"], bad.error["column"]) == ("invalid_value", 3, "n")
    unknown = run_parser(tmp_path / "3", content, {"column_types": {"nope": "text"}})
    assert unknown.error["code"] == "unknown_column"


@pytest.mark.req("FR-PREP-002")
def test_an_unknown_type_or_option_and_an_option_of_another_format_are_refused(
    tmp_path: Path,
) -> None:
    content = csv_bytes("a,b\n1,2\n")
    cases: list[tuple[dict[str, object], str]] = [
        ({"column_types": {"a": "money"}}, "invalid_option"),
        ({"delimiter": "xx"}, "invalid_option"),
        ({"encoding": "ebcdic"}, "invalid_option"),
        ({"sheet": "A"}, "option_not_applicable"),
        ({"header_row": -1}, "invalid_option"),
        ({"nonsense": 1}, "invalid_option"),
    ]
    for number, (job, code) in enumerate(cases):
        result = run_parser(tmp_path / str(number), content, job)
        assert not result.ok, job
        assert result.error["code"] == code, job


@pytest.mark.req("FR-PREP-002")
def test_a_ragged_row_is_an_error_with_its_row_never_padded(tmp_path: Path) -> None:
    result = run_parser(tmp_path, csv_bytes("a,b\n1,2\n3\n"))
    assert not result.ok
    assert (result.error["code"], result.error["row"]) == ("ragged_row", 3)
    assert result.table is None


@pytest.mark.req("FR-PREP-002")
def test_duplicate_and_empty_column_names_are_renamed_and_reported(tmp_path: Path) -> None:
    result = run_parser(tmp_path, csv_bytes("a,a,\n1,2,3\n"), {"header_row": 1})
    assert [c["name"] for c in result.report["columns"]] == ["a", "a_2", "column_3"]
    assert {"code": "renamed_columns", "count": 2} in result.report["warnings"]


@pytest.mark.req("FR-PREP-001")
def test_an_empty_file_and_a_file_of_the_wrong_kind_are_errors_not_crashes(tmp_path: Path) -> None:
    assert run_parser(tmp_path / "1", b"").error["code"] == "empty_file"
    assert run_parser(tmp_path / "2", b"PK\x03\x04 not a workbook").error["code"] in {
        "invalid_excel"
    }
    assert run_parser(tmp_path / "3", b"PAR1 not parquet at all PAR1").error["code"] == (
        "invalid_parquet"
    )


@pytest.mark.req("FR-PREP-001")
def test_a_large_csv_is_written_in_several_batches_and_every_row_is_kept(tmp_path: Path) -> None:
    count = 150_000
    body = "".join(f"{i},{i * 2}\n" for i in range(count))
    result = run_parser(tmp_path, csv_bytes("a,b\n" + body))
    assert result.table is not None
    assert result.table.num_rows == count
    assert result.table.column("b")[count - 1].as_py() == (count - 1) * 2


# --- A number is never rounded: a column that cannot hold it exactly stays text -------------


@pytest.mark.req("FR-PREP-002", "FR-PREP-001")
def test_csv_numbers_a_float_cannot_hold_exactly_keep_the_column_text(tmp_path: Path) -> None:
    result = run_parser(
        tmp_path / "a", csv_bytes("n\n12345678901234567.0\n1.5\n12345678901234567\n")
    )
    assert result.types() == {"n": "text"}
    assert result.table is not None
    assert result.table.column("n").to_pylist() == [
        "12345678901234567.0",
        "1.5",
        "12345678901234567",
    ]
    # Whole numbers alone are integers, exactly; 15 digits and a decimal are a float.
    ints = run_parser(tmp_path / "b", csv_bytes("n\n12345678901234567\n9223372036854775807\n"))
    assert ints.types() == {"n": "integer"}
    floats = run_parser(tmp_path / "c", csv_bytes("n\n12345678901234.5\n1e300\n"))
    assert floats.types() == {"n": "float"}
    forced = run_parser(
        tmp_path / "d", csv_bytes("n\n12345678901234567.0\n"), {"column_types": {"n": "float"}}
    )
    assert forced.error["code"] == "invalid_value"


@pytest.mark.req("FR-PREP-001")
def test_json_integers_and_floats_beyond_2_to_the_53_are_not_rounded(tmp_path: Path) -> None:
    big = 2**60 + 1
    mixed = run_parser(tmp_path / "a", csv_bytes(f'{{"n": {big}}}\n{{"n": 1.5}}\n'))
    assert mixed.types() == {"n": "text"}
    assert {"code": "mixed_types", "columns": ["n"], "count": 1} in mixed.report["warnings"]
    assert mixed.table is not None
    assert mixed.table.column("n").to_pylist() == [str(big), "1.5"]
    alone = run_parser(tmp_path / "b", csv_bytes(f'{{"n": {big}}}\n'))
    assert alone.types() == {"n": "integer"}
    assert alone.table is not None
    assert alone.table.column("n").to_pylist() == [big]
    long_float = run_parser(tmp_path / "c", csv_bytes('{"n": 12345678901234567.0}\n{"n": 2.5}\n'))
    assert long_float.types() == {"n": "text"}
    forced = run_parser(
        tmp_path / "d", csv_bytes(f'{{"n": {big}}}\n'), {"column_types": {"n": "float"}}
    )
    assert forced.error["code"] == "invalid_value"


@pytest.mark.req("FR-PREP-001")
def test_excel_integers_beyond_2_to_the_53_beside_decimals_are_not_rounded(tmp_path: Path) -> None:
    import openpyxl  # type: ignore[import-untyped]  # openpyxl ships no type stubs

    book = openpyxl.Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.append(["n"])
    sheet.append([2**60 + 1])
    sheet.append([1.5])
    sink = io.BytesIO()
    book.save(sink)
    # Excel stores numbers as doubles; a whole number written out in full is a file of another
    # producer, and it is read as the integer it is.
    book_bytes = support.rewritten_zip(
        sink.getvalue(),
        {
            "xl/worksheets/sheet1.xml": zipfile.ZipFile(sink)
            .read("xl/worksheets/sheet1.xml")
            .replace(b"1.152921504606847e+18", str(2**60 + 1).encode())
        },
    )
    result = run_parser(tmp_path, book_bytes)
    assert result.types() == {"n": "text"}
    assert result.table is not None
    assert result.table.column("n").to_pylist() == [str(2**60 + 1), "1.5"]
    assert any(w["code"] == "mixed_types" for w in result.report["warnings"])


# --- What Excel did not store is reported, never hidden -------------------------------------


@pytest.mark.req("FR-PREP-001", "FR-PREP-003")
def test_an_xls_error_cell_is_imported_empty_and_the_report_says_errors_are_not_distinguished() -> (
    None
):
    import tempfile

    with tempfile.TemporaryDirectory() as folder:
        result = run_parser_on(Path(folder), FIXTURES / "errors.xls")
        assert result.ok, result.report
        assert result.table is not None
        # The library gives an error cell as an empty one; the report must always say so for .xls.
        assert result.table.column("val").to_pylist() == [5, None, 7]
        assert {"code": "xls_errors_not_distinguished"} in result.report["warnings"]
    with tempfile.TemporaryDirectory() as folder:
        sales = run_parser_on(Path(folder), FIXTURES / "sales.xls")
        assert {"code": "xls_errors_not_distinguished"} in sales.report["warnings"]


@pytest.mark.req("FR-PREP-001")
def test_a_formula_with_no_stored_value_is_reported_as_not_calculated(tmp_path: Path) -> None:
    import openpyxl  # type: ignore[import-untyped]  # openpyxl ships no type stubs

    book = openpyxl.Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.append(["a", "b"])
    sheet.append([1, "=A2*2"])
    sheet.append([2, "=A3*2"])
    sink = io.BytesIO()
    book.save(sink)
    result = run_parser(tmp_path, sink.getvalue())
    assert result.ok
    assert {"code": "uncalculated_formulas", "count": 2} in result.report["warnings"]
    plain = run_parser(tmp_path / "p", sales_workbook())
    assert not any(w["code"] == "uncalculated_formulas" for w in plain.report["warnings"])
