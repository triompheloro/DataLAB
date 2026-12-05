# SPDX-License-Identifier: AGPL-3.0-or-later
"""Request and response types of the prepare module (resources.md, "Connect and prepare";
FR-PREP-001 to -003, -010).

The parser's report is the only thing that comes back from the parser sandbox besides the Parquet
file, and it is as hostile as the file: it is read as data, against these types, with their bounds,
and nothing in it is trusted to be what it says.
"""

import uuid
from datetime import datetime
from typing import Annotated, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints

ColumnType = Literal["integer", "float", "boolean", "date", "datetime", "text"]
Format = Literal["csv", "tsv", "excel", "parquet", "json"]
State = Literal["receiving", "complete", "parsed"]
ShortText = Annotated[str, StringConstraints(max_length=255)]
MAX_COLUMNS: Final = 4096
MAX_PREVIEW_ROWS: Final = 20
# The most the report may be, read from the sandbox's output.
MAX_REPORT_BYTES: Final = 8 * 1024 * 1024
FileName = Annotated[
    str, StringConstraints(min_length=1, max_length=255, pattern=r"^[^\x00-\x1f\x7f]+$")
]


class UploadRequest(BaseModel):
    """`POST /uploads`: the file to come. The name is metadata; the bytes are in the parts."""

    model_config = ConfigDict(extra="forbid")

    workspace_id: uuid.UUID
    filename: FileName
    size_bytes: Annotated[int, Field(ge=1)]


class Upload(BaseModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    filename: str
    size_bytes: int
    # Each part but the last has exactly this many bytes; `PUT /uploads/{id}/parts/{n}`, n from 1.
    part_bytes: int
    part_count: int
    state: State
    created_at: datetime


class Overrides(BaseModel):
    """The user's choices for a parse, each one replacing what was detected (FR-PREP-002, -003).
    A choice that does not apply to the file's format is refused by the parser."""

    model_config = ConfigDict(extra="forbid")

    format: Format | None = None
    encoding: ShortText | None = None
    delimiter: Annotated[str, StringConstraints(min_length=1, max_length=1)] | None = None
    quote: Annotated[str, StringConstraints(max_length=1)] | None = None
    # The row, from 1, that names the columns; 0: none, the columns are `column_1`, `column_2`…
    header_row: Annotated[int, Field(ge=0, le=1_000_000)] | None = None
    column_types: Annotated[dict[ShortText, ColumnType], Field(max_length=MAX_COLUMNS)] | None = (
        None
    )
    sheet: ShortText | None = None
    table: ShortText | None = None
    range: Annotated[str, StringConstraints(max_length=32)] | None = None


class ReportColumn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(min_length=1, max_length=263)]
    type: ColumnType


class ReportError(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Annotated[str, StringConstraints(pattern=r"^[a-z_]{1,64}$")]
    detail: Annotated[str, StringConstraints(max_length=200)] = ""
    row: Annotated[int, Field(ge=1)] | None = None
    column: Annotated[str, StringConstraints(max_length=255)] | None = None


class Report(BaseModel):
    """What the parser wrote: valid, or an error, and the detection and a preview."""

    model_config = ConfigDict(extra="forbid")

    ok: bool
    mode: Literal["inspect", "parse"] | None = None
    detected: dict[ShortText, JsonValue] = Field(default_factory=dict, max_length=32)
    columns: Annotated[list[ReportColumn], Field(max_length=MAX_COLUMNS)] = Field(
        default_factory=list
    )
    rows: Annotated[list[list[JsonValue]], Field(max_length=MAX_PREVIEW_ROWS)] = Field(
        default_factory=list
    )
    rows_scanned: Annotated[int, Field(ge=0)] = 0
    row_count: Annotated[int, Field(ge=0)] | None = None
    warnings: Annotated[list[dict[ShortText, JsonValue]], Field(max_length=100)] = Field(
        default_factory=list
    )
    bytes: Annotated[int, Field(ge=0)] | None = None
    error: ReportError | None = None


class Inspection(BaseModel):
    """`POST /uploads/{id}/inspect`: how the file is read, and its first rows."""

    upload_id: uuid.UUID
    detected: dict[str, JsonValue]
    columns: list[ReportColumn]
    rows: list[list[JsonValue]]
    # The rows read to give the types; `row_count` only when the whole file was read.
    rows_scanned: int
    row_count: int | None
    warnings: list[dict[str, JsonValue]]


class Parsed(BaseModel):
    """`POST /uploads/{id}/parse`: the file read as the overrides say, and written as Parquet."""

    upload_id: uuid.UUID
    state: State
    detected: dict[str, JsonValue]
    columns: list[ReportColumn]
    rows: list[list[JsonValue]]
    row_count: int
    bytes: int
    warnings: list[dict[str, JsonValue]]


class ReplaceRequest(BaseModel):
    """`POST /uploads/{id}/replace`: this parsed upload takes the place of `replaces`."""

    model_config = ConfigDict(extra="forbid")

    replaces: uuid.UUID


class Replaced(BaseModel):
    source_id: uuid.UUID
    replaced_id: uuid.UUID
