# SPDX-License-Identifier: AGPL-3.0-or-later
"""Parsing an upload in the parser sandbox (NFR-SEC-009, T-SBX-08; sandbox.md, "Sandbox kinds").

The raw file is never opened here. A sandbox of the parser image is given it read-only and an
empty folder to write in; it has no network and no token. When it has ended, what it wrote is read
as data: a report, bounded and validated against its type, and a Parquet file that is only checked
for its size and its first and last bytes. The folders are removed whatever happened.
"""

import asyncio
import json
import uuid
from pathlib import Path
from typing import Final, Protocol

from datalab_common.database import Database
from datalab_common.errors import (
    FieldProblem,
    ServiceUnavailableError,
    ValidationFailedError,
)
from datalab_common.logs import get_logger
from datalab_common.storage import LocalStorage
from pydantic import ValidationError

from datalab_api.prepare import files, schemas

log = get_logger(__name__)
# The codes of the parser that a user is told; any other is told as `parse_failed`.
KNOWN_CODES: Final = frozenset(
    {
        "archive_too_dense",
        "archive_too_large",
        "cell_too_large",
        "empty_file",
        "invalid_csv",
        "invalid_encoding",
        "invalid_excel",
        "invalid_job",
        "invalid_json",
        "invalid_option",
        "invalid_parquet",
        "invalid_value",
        "no_input",
        "not_found",
        "option_not_applicable",
        "output_too_large",
        "parse_failed",
        "ragged_row",
        "record_too_large",
        "resource_limit",
        "too_many_columns",
        "too_many_rows",
        "unknown_column",
        "unsafe_xml",
        "unsupported_type",
    }
)


class ParserLimitError(Exception):
    """The parser sandbox was stopped at one of its limits (memory, time)."""


class ParserUnavailableError(Exception):
    """No parser sandbox could be started, reached or stopped."""


class ParserCrashedError(Exception):
    """The parser sandbox ended with an error and no report."""


class Runner(Protocol):
    """Starts a parser sandbox for an upload, waits for it and stops it: the sandbox module's
    side (the dependency order puts it after this module, so it is given in)."""

    async def run(
        self,
        database: Database,
        *,
        user_id: uuid.UUID,
        workspace_id: uuid.UUID,
        upload_id: uuid.UUID,
        identifier: uuid.UUID,
        job: str,
    ) -> None:
        """Raises ParserLimitError, ParserUnavailableError or ParserCrashedError."""
        ...


def pointer(row: int | None, column: str | None) -> str:
    """Where in the file a problem is, as a JSON Pointer into the file: its row and column."""
    path = "/file"
    if row is not None:
        path += f"/rows/{row}"
    if column is not None:
        path += "/columns/" + column.replace("~", "~0").replace("/", "~1")
    return path


def refused(report: schemas.Report) -> ValidationFailedError:
    """The 422 for a file the parser could not read: what and where, never a value."""
    error = report.error
    if error is None:
        return failed()
    code = error.code if error.code in KNOWN_CODES else "parse_failed"
    # `invalid_json` is the message of a request body that is not JSON; this one is the file's.
    message = "invalid_json_file" if code == "invalid_json" else code
    path = pointer(error.row, error.column)
    return ValidationFailedError(problems=(FieldProblem(path, code, message),))


def failed() -> ValidationFailedError:
    return ValidationFailedError(problems=(FieldProblem("/file", "parse_failed", "parse_failed"),))


def read_report(path: Path | None) -> schemas.Report:
    """The report the sandbox wrote, as data: bounded, then validated."""
    if path is None:
        raise failed()
    try:
        with path.open("rb") as handle:
            raw = handle.read(schemas.MAX_REPORT_BYTES + 1)
        if len(raw) > schemas.MAX_REPORT_BYTES:
            raise failed()
        return schemas.Report.model_validate_json(raw)
    except OSError, ValueError, ValidationError:
        raise failed() from None


def job_of(mode: str, overrides: schemas.Overrides) -> str:
    return json.dumps({"mode": mode, **overrides.model_dump(exclude_none=True)})


async def run(
    database: Database,
    storage: LocalStorage,
    runner: Runner,
    *,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    upload_id: uuid.UUID,
    mode: str,
    overrides: schemas.Overrides,
) -> tuple[schemas.Report, str]:
    """Parse the upload's raw file in a sandbox and return its report and the sandbox's identifier
    (the folder of its output, which the caller removes with `finish`, after it has taken what it
    needs of it). A file the parser refuses is a `ValidationFailedError`; a limit reached is one
    too, with the code `parse_limit`; no launcher is a `ServiceUnavailableError`."""
    identifier = uuid.uuid4()
    sandbox = identifier.hex
    await asyncio.to_thread(files.prepare_run, storage, workspace_id, upload_id, sandbox)
    try:
        await runner.run(
            database,
            user_id=user_id,
            workspace_id=workspace_id,
            upload_id=upload_id,
            identifier=identifier,
            job=job_of(mode, overrides),
        )
        report = read_report(
            await asyncio.to_thread(
                files.output_path, storage, workspace_id, upload_id, sandbox, files.REPORT
            )
        )
    except ParserLimitError:
        await finish(storage, workspace_id, upload_id, sandbox)
        raise ValidationFailedError(
            problems=(FieldProblem("/file", "parse_limit", "parse_limit"),)
        ) from None
    except ParserUnavailableError:
        await finish(storage, workspace_id, upload_id, sandbox)
        raise ServiceUnavailableError() from None
    except ParserCrashedError:
        await finish(storage, workspace_id, upload_id, sandbox)
        log.warning("prepare.parser_crashed", "The parser sandbox ended with an error")
        raise failed() from None
    except BaseException:
        await finish(storage, workspace_id, upload_id, sandbox)
        raise
    if not report.ok:
        await finish(storage, workspace_id, upload_id, sandbox)
        raise refused(report)
    return report, sandbox


async def finish(
    storage: LocalStorage, workspace_id: uuid.UUID, upload_id: uuid.UUID, sandbox: str
) -> None:
    await asyncio.to_thread(files.finish_run, storage, workspace_id, upload_id, sandbox)
