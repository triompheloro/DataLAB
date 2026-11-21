# SPDX-License-Identifier: AGPL-3.0-or-later
"""The exception hierarchy of every service and its problem JSON (NFR-REL-007).

Each exception class carries a stable `code` and an HTTP status (API conventions, "Errors").
`problem()` turns one into the RFC 9457 body: translated `title` and `detail`, the `code`, the
`reference` (the request's correlation identifier, which is in the server's log lines) and, for
400 and 422, one entry per problem. A response never contains a stack trace, SQL, a file path,
an internal host name or a data value: titles and details come only from the message files.
"""

from dataclasses import dataclass, field
from typing import ClassVar, Final

from pydantic import BaseModel, ConfigDict

from datalab_common import i18n

PROBLEM_JSON: Final = "application/problem+json"
TYPE_BASE: Final = "https://datalab.invalid/errors/"


@dataclass(frozen=True, slots=True)
class Position:
    """A character range in code or an expression, end exclusive."""

    start: int
    end: int


@dataclass(frozen=True, slots=True)
class FieldProblem:
    """One problem of a 400 or 422 response. `path` is a JSON Pointer into the request body;
    `message_key` names a message under `fields.` in the message files."""

    path: str
    code: str
    message_key: str
    position: Position | None = None


class DataLabError(Exception):
    """Root of the hierarchy. Raise a subclass; never this class directly."""

    code: ClassVar[str] = "internal_error"
    status: ClassVar[int] = 500

    def __init__(
        self,
        message: str = "",
        *,
        problems: tuple[FieldProblem, ...] = (),
        retry_after: int | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        # `message` is for developers; it never reaches a response or a log line.
        super().__init__(message or self.code)
        self.problems = problems
        self.retry_after = retry_after
        # Response headers the client needs, such as `Allow` on a 405.
        self.headers = dict(headers or {})


class MalformedRequestError(DataLabError):
    code, status = "malformed_request", 400


class NotAuthenticatedError(DataLabError):
    code, status = "not_authenticated", 401


class PermissionDeniedError(DataLabError):
    code, status = "permission_denied", 403


class ReauthenticationRequiredError(DataLabError):
    """A sensitive action needs a sign-in within the last 10 minutes (authentication.md,
    "Sessions", Re-authentication); the client starts one with POST /auth/reauthenticate."""

    code, status = "reauthentication_required", 403


class NotFoundError(DataLabError):
    code, status = "not_found", 404


class MethodNotAllowedError(DataLabError):
    code, status = "method_not_allowed", 405


class ConflictError(DataLabError):
    code, status = "conflict", 409


class PreconditionFailedError(DataLabError):
    code, status = "precondition_failed", 412


class PayloadTooLargeError(DataLabError):
    code, status = "payload_too_large", 413


class UnsupportedMediaTypeError(DataLabError):
    code, status = "unsupported_media_type", 415


class ValidationFailedError(DataLabError):
    code, status = "validation_failed", 422


class RateLimitedError(DataLabError):
    code, status = "rate_limited", 429


class InternalError(DataLabError):
    code, status = "internal_error", 500


class ServiceUnavailableError(DataLabError):
    code, status = "service_unavailable", 503


def all_codes() -> dict[str, int]:
    """Every error code with its status, for the message-file test and the OpenAPI file."""
    found: dict[str, int] = {}
    pending: list[type[DataLabError]] = [DataLabError]
    while pending:
        kind = pending.pop()
        found[kind.code] = kind.status
        pending.extend(kind.__subclasses__())
    return found


@dataclass(frozen=True, slots=True)
class Problem:
    status: int
    body: dict[str, object] = field(default_factory=dict)
    headers: dict[str, str] = field(default_factory=dict)


class ProblemPosition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    start: int
    end: int


class ProblemEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    path: str
    code: str
    message: str
    position: ProblemPosition | None = None


class ProblemBody(BaseModel):
    """The problem JSON of API conventions, "Errors"; the model the OpenAPI file will use."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    type: str
    title: str
    status: int
    code: str
    detail: str
    reference: str
    errors: list[ProblemEntry] | None = None


def problem(error: DataLabError, *, reference: str, language: str) -> Problem:
    entries = None
    if error.status in {400, 422}:
        entries = [
            ProblemEntry(
                path=item.path,
                code=item.code,
                message=i18n.message(language, f"fields.{item.message_key}"),
                position=(
                    ProblemPosition(start=item.position.start, end=item.position.end)
                    if item.position is not None
                    else None
                ),
            )
            for item in error.problems
        ]
    body = ProblemBody(
        type=TYPE_BASE + error.code.replace("_", "-"),
        title=i18n.message(language, f"errors.{error.code}.title"),
        status=error.status,
        code=error.code,
        detail=i18n.message(language, f"errors.{error.code}.detail"),
        reference=reference,
        errors=entries,
    )
    headers = {**error.headers, "Content-Language": language}
    if error.retry_after is not None and error.status in {429, 503}:
        headers["Retry-After"] = str(error.retry_after)
    return Problem(status=error.status, body=body.model_dump(exclude_none=True), headers=headers)
