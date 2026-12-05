# SPDX-License-Identifier: AGPL-3.0-or-later
"""Entry point of the parser sandbox: `python -I -m datalab_parser`.

Reads `DL_PARSE_JOB`, parses `/input/original` and writes `report.json` (and, to parse,
`parsed.parquet`) into `/output`. The report is written last, whatever happened: an error is a
report with `ok` false. The sandbox's own limits (memory, time, processes, file size) stop what
the parser's cannot, and then there is no report at all.
"""

import json
import os
import sys
from pathlib import Path
from typing import Final

from datalab_parser import delimited, excel, job, jsonfile, limits, parquetfile, table
from datalab_parser import encoding as encodings
from datalab_parser.errors import ParseError

INPUT: Final = Path(os.environ.get("DL_PARSE_INPUT", "/input/original"))
OUTPUT: Final = Path(os.environ.get("DL_PARSE_OUTPUT", "/output"))
PARQUET: Final = "parsed.parquet"
REPORT: Final = "report.json"


def detect_format(sample: bytes, truncated: bool, wanted: str | None) -> tuple[str, str | None]:
    """The format of the file by its content, never its name; for JSON, also the layout."""
    if wanted == "parquet" or (wanted is None and sample.startswith(parquetfile.MAGIC)):
        return "parquet", None
    if wanted == "excel" or (wanted is None and (excel.is_zip(sample) or excel.is_xls(sample))):
        return "excel", None
    if wanted in ("csv", "tsv"):
        return wanted, None
    encoding = encodings.detect(sample, truncated)
    layout = jsonfile.looks_like_json(sample, encoding)
    if wanted == "json" or (wanted is None and layout is not None):
        if layout is None:
            raise ParseError("invalid_json", "the file is not JSON of a supported layout")
        return "json", layout
    return "csv", None


def run(spec: dict[str, object]) -> dict[str, object]:
    inspecting = spec["mode"] == "inspect"
    sample_rows = limits.SAMPLE_ROWS if inspecting else None
    output = None if inspecting else OUTPUT / PARQUET
    if not INPUT.is_file() or INPUT.is_symlink():
        raise ParseError("no_input", "there is no file to parse")
    sample, truncated = encodings.read_sample(INPUT)
    if not sample:
        raise ParseError("empty_file", "the file is empty")
    wanted = spec.get("format")
    found, layout = detect_format(sample, truncated, str(wanted) if wanted else None)
    job.refuse_inapplicable(spec, found)
    column_types = {str(k): str(v) for k, v in dict(spec.get("column_types") or {}).items()}  # type: ignore[call-overload]
    detected: dict[str, object]
    if found == "parquet":
        result = parquetfile.parse(INPUT, output, sample=sample_rows)
        detected = {"format": "parquet"}
    else:
        if found in ("csv", "tsv"):
            source, detected = delimited.open_source(INPUT, spec, tab=found == "tsv")
        elif found == "json":
            source, detected = jsonfile.open_source(
                INPUT, spec, layout or "lines", sample=sample_rows
            )
        else:
            source, detected = excel.open_source(INPUT, spec, xls=excel.is_xls(sample))
        result = table.build(source, column_types, output=output, sample=sample_rows)
    report: dict[str, object] = {
        "ok": True,
        "mode": spec["mode"],
        "detected": detected,
        "columns": result.columns,
        "rows": result.preview,
        "rows_scanned": result.row_count,
        "row_count": result.row_count if result.complete else None,
        "warnings": result.warnings,
    }
    if output is not None:
        size = output.stat().st_size
        if size > limits.MAX_OUTPUT_BYTES:
            raise ParseError("output_too_large", "the Parquet file is larger than the limit")
        report["bytes"] = size
    return report


def main() -> int:
    try:
        spec = job.load(os.environ.get("DL_PARSE_JOB"))
        report = run(spec)
    except ParseError as error:
        report = {"ok": False, "error": error.as_report()}
    except MemoryError:
        report = {"ok": False, "error": {"code": "resource_limit", "detail": "out of memory"}}
    except Exception:
        report = {"ok": False, "error": {"code": "parse_failed", "detail": ""}}
    if not report["ok"]:
        (OUTPUT / PARQUET).unlink(missing_ok=True)
    (OUTPUT / REPORT).write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
