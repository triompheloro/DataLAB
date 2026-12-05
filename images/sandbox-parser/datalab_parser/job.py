# SPDX-License-Identifier: AGPL-3.0-or-later
"""The job the parser is given: a mode and the user's overrides, validated before anything else.

The job arrives in the environment of the sandbox, as JSON, from the launcher. It is user input:
every field has a type, a bound and a place; an unknown field is refused.
"""

import json
from typing import Final

from datalab_parser.errors import ParseError

MODES: Final = ("inspect", "parse")
FORMATS: Final = ("csv", "tsv", "excel", "parquet", "json")
STRINGS: Final = ("encoding", "delimiter", "quote", "sheet", "table", "range", "format")
MAX_STRING: Final = 255
MAX_JOB_BYTES: Final = 64 * 1024
# The overrides each format takes; any other is refused rather than ignored.
APPLICABLE: Final = {
    "csv": {"encoding", "delimiter", "quote", "header_row", "column_types"},
    "tsv": {"encoding", "delimiter", "quote", "header_row", "column_types"},
    "json": {"encoding", "column_types"},
    "excel": {"sheet", "table", "range", "header_row", "column_types"},
    "parquet": set(),
}


def load(raw: str | None) -> dict[str, object]:
    if raw is None or len(raw) > MAX_JOB_BYTES:
        raise ParseError("invalid_job", "no job, or one that is too large")
    try:
        job = json.loads(raw)
    except ValueError:
        raise ParseError("invalid_job", "the job is not JSON") from None
    if not isinstance(job, dict):
        raise ParseError("invalid_job", "the job is not an object")
    if job.get("mode") not in MODES:
        raise ParseError("invalid_job", "unknown mode")
    for key, value in job.items():
        _check(key, value)
    return job


def _check(key: str, value: object) -> None:
    if key == "mode":
        return
    if key in STRINGS:
        if not isinstance(value, str) or len(value) > MAX_STRING:
            raise ParseError("invalid_option", "not a short text", column=key)
        if key == "format" and value not in FORMATS:
            raise ParseError("invalid_option", "unknown format", column=key)
    elif key == "header_row":
        if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 1_000_000:
            raise ParseError("invalid_option", "not a row number", column=key)
    elif key == "column_types":
        if not isinstance(value, dict) or len(value) > 4096:
            raise ParseError("invalid_option", "not a map of column types", column=key)
        if not all(
            isinstance(name, str) and isinstance(kind, str) and len(name) <= MAX_STRING
            for name, kind in value.items()
        ):
            raise ParseError("invalid_option", "not a map of column types", column=key)
    else:
        raise ParseError("invalid_option", "unknown option", column=key[:64])


def refuse_inapplicable(job: dict[str, object], kind: str) -> None:
    for key in job:
        if key not in ("mode", "format") and key not in APPLICABLE[kind]:
            raise ParseError(
                "option_not_applicable", f"the option does not apply to {kind}", column=key
            )
