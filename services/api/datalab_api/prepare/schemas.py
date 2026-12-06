# SPDX-License-Identifier: AGPL-3.0-or-later
"""Request and response types of the prepare module (resources.md, "Connect and prepare";
FR-PREP-001 to -003, -010).

The parser's report is the only thing that comes back from the parser sandbox besides the Parquet
file, and it is as hostile as the file: it is read as data, against these types, with their bounds,
and nothing in it is trusted to be what it says.
"""

import uuid
from datetime import datetime
from typing import Annotated, Any, Final, Literal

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


# --- Connections (resources.md, "Connect and prepare"; WP-M2-04) ---------------------------

# What a host may be written as: a name, an IPv4 address or a bracketed IPv6 address. The guard
# decides whether it may be connected to; this only keeps the text a host.
HOST_PATTERN: Final = r"^[A-Za-z0-9._:\[\]-]{1,253}$"
Host = Annotated[str, StringConstraints(pattern=HOST_PATTERN)]
Name = Annotated[
    str, StringConstraints(min_length=1, max_length=255, pattern=r"^[^\x00-\x1f\x7f]+$")
]
DatabaseName = Annotated[
    str, StringConstraints(min_length=1, max_length=128, pattern=r"^[^\x00-\x1f\x7f]+$")
]
# A credential is any text of a bounded size; it is never shown back.
CredentialText = Annotated[str, StringConstraints(min_length=1, max_length=256)]
PasswordText = Annotated[str, StringConstraints(min_length=1, max_length=1024)]
FailureCode = Literal[
    "unreachable",
    "authentication_failed",
    "tls_failed",
    "timeout",
    "failed",
    "destination_refused",
]


class TlsSettings(BaseModel):
    """TLS is always on. `verify` is on unless the connection turns it off (audited as
    `connection.tls_verification_disabled`); `ca_certificate` is a PEM bundle of the authority
    that signed the server's certificate, instead of the system's (FR-PREP-008)."""

    model_config = ConfigDict(extra="forbid")

    verify: bool = True
    ca_certificate: Annotated[str, StringConstraints(max_length=65536)] | None = None


class ConnectionSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host: Host
    port: Annotated[int, Field(ge=1, le=65535)]
    database: DatabaseName
    tls: TlsSettings = Field(default_factory=TlsSettings)


class ConnectionCredentials(BaseModel):
    """Write-only: no response holds them (FR-PREP-006)."""

    model_config = ConfigDict(extra="forbid")

    user: CredentialText
    password: PasswordText


class CredentialsChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user: CredentialText | None = None
    password: PasswordText | None = None


class ConnectionRequest(BaseModel):
    """`POST /connections`: tested, and saved only if the test succeeds."""

    model_config = ConfigDict(extra="forbid")

    workspace_id: uuid.UUID
    folder_id: uuid.UUID | None = None
    name: Name
    description: Annotated[str, StringConstraints(max_length=2000)] = ""
    connection_type: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
    settings: ConnectionSettings
    credentials: ConnectionCredentials


class ConnectionTestRequest(BaseModel):
    """`POST /connections/test`: the values of a connection that is not saved."""

    model_config = ConfigDict(extra="forbid")

    workspace_id: uuid.UUID
    connection_type: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
    settings: ConnectionSettings
    credentials: ConnectionCredentials


class ConnectionChange(BaseModel):
    """`PATCH /connections/{id}`: new settings and/or new credentials, tested before they are
    kept. The name and description are those of the object (`PATCH /objects/{id}`)."""

    model_config = ConfigDict(extra="forbid")

    settings: ConnectionSettings | None = None
    credentials: CredentialsChange | None = None


class Connection(BaseModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    connection_type: str
    settings: ConnectionSettings
    # The credentials are stored and never returned.
    has_credentials: bool
    created_at: datetime
    updated_at: datetime


class ConnectionTest(BaseModel):
    """The outcome of a test: `ok` with the time it took and the tables visible, or the driver's
    own message with a `code` for the hint to show (SCR-PREP-01)."""

    ok: bool
    latency_ms: int | None = None
    table_count: int | None = None
    code: FailureCode | None = None
    message: str | None = None


class ConnectorType(BaseModel):
    id: str
    name: str
    config_schema: dict[str, JsonValue]


class ConnectorTypes(BaseModel):
    items: list[ConnectorType]


class StepTypeDefinition(BaseModel):
    """A step type of the catalogue (steps.md, "Step type definition"); `title` and `summary` are
    by language."""

    type: str
    version: int
    language: Literal["sql", "python"]
    targets: list[str]
    category: str
    title: dict[str, str]
    params_schema: dict[str, JsonValue]
    form: list[dict[str, JsonValue]]
    summary: dict[str, str]
    requirements: list[str]


class StepTypes(BaseModel):
    items: list[StepTypeDefinition]


class SchemaName(BaseModel):
    name: str


class SchemaNames(BaseModel):
    items: list[SchemaName]


class TableEntry(BaseModel):
    name: str
    kind: Literal["table", "view"]


class TableEntries(BaseModel):
    items: list[TableEntry]


class ColumnEntry(BaseModel):
    name: str
    type: str
    nullable: bool
    position: int


class ColumnEntries(BaseModel):
    items: list[ColumnEntry]


class PreviewColumn(BaseModel):
    name: str
    type: str


class Preview(BaseModel):
    """The first rows of a table or view. A decimal, an integer beyond 2^53, a date or a time is
    its exact text; nothing is rounded."""

    columns: list[PreviewColumn]
    rows: list[list[JsonValue]]


# --- Code of a step (steps.md, "Generation and matching"; WP-M2-24) ---------------------------

NAME_PATTERN: Final = r"^[A-Za-z_][A-Za-z0-9_]*$"
MAX_CODE_CHARS: Final = 100_000
MAX_INPUTS: Final = 64
InputName = Annotated[str, StringConstraints(min_length=1, max_length=64, pattern=NAME_PATTERN)]


class StepCodeColumn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(min_length=1, max_length=1000)]
    type: Annotated[str, StringConstraints(min_length=1, max_length=100)]


class StepCodeInput(BaseModel):
    """An input of the step: the name the code gives it and, when the client knows them, its
    columns and their types."""

    model_config = ConfigDict(extra="forbid")

    name: InputName
    columns: list[StepCodeColumn] = Field(default_factory=list, max_length=MAX_COLUMNS)


class StepCodeContext(BaseModel):
    """What the code needs besides the parameters: the inputs of the step (one is written
    `{input}`, several `{name}`) and the name of its output."""

    model_config = ConfigDict(extra="forbid")

    inputs: list[StepCodeInput] = Field(min_length=1, max_length=MAX_INPUTS)
    output: Annotated[str, StringConstraints(max_length=64, pattern=NAME_PATTERN)] | None = None


StepTypeName = Annotated[str, StringConstraints(min_length=1, max_length=100)]


class GenerateRequest(BaseModel):
    """`POST /steps/generate`."""

    model_config = ConfigDict(extra="forbid")

    type: StepTypeName
    type_version: Annotated[int, Field(ge=1, le=1_000_000)]
    params: dict[ShortText, Any] = Field(max_length=200)
    language: Literal["sql", "python"]
    context: StepCodeContext


class GeneratedCode(BaseModel):
    code: str


class MatchRequest(BaseModel):
    """`POST /steps/match`."""

    model_config = ConfigDict(extra="forbid")

    type: StepTypeName
    language: Literal["sql", "python"]
    code: Annotated[str, StringConstraints(max_length=MAX_CODE_CHARS)]
    context: StepCodeContext


class StepMatched(BaseModel):
    """The code is an instance of the type: the form follows with these parameters."""

    match: Literal[True] = True
    params: dict[str, JsonValue]


class StepNotMatched(BaseModel):
    """The code is not: `reason` is a code (never a piece of the code), `closest_type` another
    type the code is an instance of, when there is one."""

    match: Literal[False] = False
    reason: str
    closest_type: str | None


StepMatch = StepMatched | StepNotMatched
