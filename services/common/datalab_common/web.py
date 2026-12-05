# SPDX-License-Identifier: AGPL-3.0-or-later
"""The base of every service's HTTP application (NFR-OPS-004, NFR-OPS-005, NFR-REL-007).

`create_app()` returns a FastAPI application with:

- the request middleware: correlation identifier bound for the request and returned in
  `X-DL-Request-Id`, one `http.request` log line per request, request metrics, and a problem
  JSON 500 for any unhandled exception, logged once at level `error` with its reference;
- problem JSON for every DataLab error and for the framework's own errors;
- `/healthz` (the process answers) and `/readyz` (every readiness check passes);
- a Prometheus registry, served by `metrics_app()` on the internal metrics port.
"""

import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Final, Literal, cast

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from prometheus_client import CollectorRegistry, Counter, Histogram, make_asgi_app
from pydantic import BaseModel
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from datalab_common import correlation, errors, i18n
from datalab_common.clock import Clock, SystemClock
from datalab_common.logs import get_logger

HEALTH_PATHS: Final = frozenset({"/healthz", "/readyz"})
UNMATCHED_ROUTE: Final = "unmatched"
# Metric labels take a bounded set of values (conventions.md, "Metrics"): any other method a
# client sends is counted as `other`.
METHODS: Final = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})
# Headers of the framework's errors that the client needs (RFC 9110: `Allow` on a 405).
PASSED_HEADERS: Final = ("allow", "www-authenticate", "retry-after")
STATUS_ERRORS: Final[Mapping[int, type[errors.DataLabError]]] = {
    400: errors.MalformedRequestError,
    401: errors.NotAuthenticatedError,
    403: errors.PermissionDeniedError,
    404: errors.NotFoundError,
    405: errors.MethodNotAllowedError,
    409: errors.ConflictError,
    412: errors.PreconditionFailedError,
    413: errors.PayloadTooLargeError,
    415: errors.UnsupportedMediaTypeError,
    422: errors.ValidationFailedError,
    429: errors.RateLimitedError,
    503: errors.ServiceUnavailableError,
}
FIELD_CODES: Final = {
    "missing": "missing",
    "extra_forbidden": "unknown_field",
    "json_invalid": "invalid_json",
}

log = get_logger(__name__)

ReadinessCheck = Callable[[], Awaitable[bool]]


class Health(BaseModel):
    status: Literal["ok"]


class Readiness(BaseModel):
    status: Literal["ready", "not_ready"]
    checks: dict[str, Literal["ok", "failed"]]


@dataclass
class ServiceState:
    """What the base keeps on `app.state.datalab`."""

    service: str
    clock: Clock
    registry: CollectorRegistry
    readiness: dict[str, ReadinessCheck] = field(default_factory=dict)


def problem_response(request: Request, error: errors.DataLabError) -> JSONResponse:
    reference = correlation.current() or correlation.new()
    language = i18n.negotiate(request.headers.get("accept-language"))
    built = errors.problem(error, reference=reference, language=language)
    return JSONResponse(
        built.body, status_code=built.status, headers=built.headers, media_type=errors.PROBLEM_JSON
    )


def _pointer(location: tuple[object, ...]) -> str:
    # FastAPI locations start with where the value was read: body, query, path, header, cookie.
    parts = [str(part).replace("~", "~0").replace("/", "~1") for part in location]
    return "/" + "/".join(parts)


async def _datalab_error(request: Request, raised: Exception) -> JSONResponse:
    error = cast("errors.DataLabError", raised)  # registered for this class only
    if error.status >= 500:
        log.error(
            "http.error",
            "Request failed",
            error=error,
            code=error.code,
            reference=correlation.current(),
        )
    return problem_response(request, error)


async def _validation_error(request: Request, raised: Exception) -> JSONResponse:
    error = cast("RequestValidationError", raised)  # registered for this class only
    # The received values (`input`) and the library's messages are dropped: only the field and
    # the kind of problem are returned, with a message from the message files.
    problems = tuple(
        errors.FieldProblem(
            path=_pointer(tuple(item.get("loc", ()))),
            code=FIELD_CODES.get(str(item.get("type")), "invalid_value"),
            message_key=FIELD_CODES.get(str(item.get("type")), "invalid_value"),
        )
        for item in error.errors()
    )
    return problem_response(request, errors.MalformedRequestError(problems=problems))


async def _http_error(request: Request, raised: Exception) -> JSONResponse:
    error = cast("HTTPException", raised)  # registered for this class only
    # The framework raises only statuses of the conventions' table. A client status outside it,
    # from a library, is answered as a malformed request rather than as a server fault.
    fallback = errors.MalformedRequestError if error.status_code < 500 else errors.InternalError
    kind = STATUS_ERRORS.get(error.status_code, fallback)
    passed = {
        name.title(): value
        for name, value in (error.headers or {}).items()
        if name.lower() in PASSED_HEADERS
    }
    return await _datalab_error(request, kind(headers=passed))


# Request limits (application-security.md, "API"; #70, decision 7).
MAX_BODY_BYTES: Final = 1024 * 1024
MAX_DEPTH: Final = 32
BODY_METHODS: Final = frozenset({"POST", "PUT", "PATCH", "DELETE"})
JSON_TYPE: Final = "application/json"
# The one route whose body is a file part, streamed to the storage by its handler, which checks the
# size against the one declared for the upload: it is not read whole here (FR-PREP-001, T-NET-06).
UPLOAD_PART: Final = re.compile(
    r"/api/v1/uploads/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/parts/[0-9]{1,5}"
)


def too_deep(body: bytes, limit: int = MAX_DEPTH) -> bool:
    """Whether JSON text nests arrays and objects deeper than `limit`; brackets inside strings
    are text. Malformed JSON is left to the parser, which names it."""
    depth = 0
    in_string = escaped = False
    for byte in body:
        if in_string:
            if escaped:
                escaped = False
            elif byte == 0x5C:  # backslash
                escaped = True
            elif byte == 0x22:  # quote
                in_string = False
        elif byte == 0x22:
            in_string = True
        elif byte in (0x5B, 0x7B):  # [ {
            depth += 1
            if depth > limit:
                return True
        elif byte in (0x5D, 0x7D):  # ] }
            depth -= 1
    return False


class LimitsMiddleware:
    """Refuses, before any handler, a body over 1 MB, of another type than JSON, or nested
    deeper than 32 levels (NFR-SEC-008, T-NET-06). The body read is passed on unchanged."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] not in BODY_METHODS
            or (scope["method"] == "PUT" and UPLOAD_PART.fullmatch(scope["path"]))
        ):
            await self.app(scope, receive, send)
            return
        body = await self._body(scope, receive)
        fault = body if isinstance(body, errors.DataLabError) else self._fault(scope, body)
        if fault is not None:
            await self._refuse(scope, receive, send, fault)
            return
        if body is None:
            return  # the client went away
        replayed = False

        async def replay() -> Message:
            nonlocal replayed
            if replayed:
                return await receive()
            replayed = True
            return {"type": "http.request", "body": body, "more_body": False}

        await self.app(scope, replay, send)

    @staticmethod
    async def _body(scope: Scope, receive: Receive) -> bytes | errors.DataLabError | None:
        """The whole body, or the refusal of one over the limit; None if the client left."""
        declared = dict(scope["headers"]).get(b"content-length")
        if declared is not None and not declared.isdigit():
            return errors.MalformedRequestError()
        if declared is not None and int(declared) > MAX_BODY_BYTES:
            return errors.PayloadTooLargeError()
        chunks: list[bytes] = []
        size = 0
        more = True
        while more:
            message = await receive()
            if message["type"] != "http.request":
                return None
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > MAX_BODY_BYTES:
                return errors.PayloadTooLargeError()
            chunks.append(chunk)
            more = message.get("more_body", False)
        return b"".join(chunks)

    @staticmethod
    def _fault(scope: Scope, body: bytes | None) -> errors.DataLabError | None:
        """Why a body read in full is refused: its type, or its nesting."""
        if not body:
            return None
        kind = dict(scope["headers"]).get(b"content-type", b"")
        if kind.split(b";")[0].strip().lower() != JSON_TYPE.encode():
            return errors.UnsupportedMediaTypeError()
        if too_deep(body):
            problem = errors.FieldProblem(path="/body", code="too_deep", message_key="too_deep")
            return errors.MalformedRequestError(problems=(problem,))
        return None

    @staticmethod
    async def _refuse(
        scope: Scope, receive: Receive, send: Send, error: errors.DataLabError
    ) -> None:
        log.info("http.refused", "Request refused before its handler", code=error.code)
        await problem_response(Request(scope, receive), error)(scope, receive, send)


class RequestMiddleware:
    """Outermost DataLab layer of every request. Pure ASGI, so that it also sees responses the
    framework produces itself and exceptions no handler caught."""

    def __init__(self, app: ASGIApp, state: ServiceState) -> None:
        self.app = app
        self.state = state
        name = state.service
        self.requests = Counter(
            f"datalab_{name}_http_requests_total",
            "HTTP requests answered",
            ("method", "route", "status"),
            registry=state.registry,
        )
        self.durations = Histogram(
            f"datalab_{name}_http_request_duration_seconds",
            "Time to answer an HTTP request",
            ("method", "route"),
            registry=state.registry,
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {
            key.decode("latin-1"): value.decode("latin-1") for key, value in scope["headers"]
        }
        identifier = correlation.from_headers(headers)
        started = self.state.clock.monotonic()
        status = 500
        response_started = False

        async def send_with_id(message: Message) -> None:
            nonlocal status, response_started
            if message["type"] == "http.response.start":
                status = message["status"]
                response_started = True
                message.setdefault("headers", [])
                message["headers"] = [
                    *[(k, v) for k, v in message["headers"] if k.lower() != b"x-dl-request-id"],
                    (correlation.HEADER.lower().encode(), identifier.encode()),
                ]
            await send(message)

        with correlation.bound(identifier):
            try:
                await self.app(scope, receive, send_with_id)
            except Exception as error:  # the last line of defence
                log.error(
                    "http.unhandled_exception",
                    "Unhandled exception",
                    error=error,
                    reference=identifier,
                )
                if not response_started:
                    await self._internal_error(scope, receive, send_with_id)
            finally:
                self._record(scope, status, started)

    async def _internal_error(self, scope: Scope, receive: Receive, send: Send) -> None:
        response = problem_response(Request(scope, receive), errors.InternalError())
        await response(scope, receive, send)

    def _record(self, scope: Scope, status: int, started: float) -> None:
        elapsed = self.state.clock.monotonic() - started
        route = scope.get("route")
        template = getattr(route, "path", UNMATCHED_ROUTE)
        method = scope["method"] if scope["method"] in METHODS else "other"
        self.requests.labels(method, template, str(status)).inc()
        self.durations.labels(method, template).observe(elapsed)
        # Health checks run every few seconds; their lines are kept for debugging only.
        level = log.debug if scope["path"] in HEALTH_PATHS else log.info
        level(
            "http.request",
            "Request answered",
            method=method,
            route=template,
            status=status,
            duration_ms=round(elapsed * 1000, 3),
        )


def create_app(
    service: str,
    *,
    clock: Clock | None = None,
    readiness: Mapping[str, ReadinessCheck] | None = None,
) -> FastAPI:
    state = ServiceState(
        service=service,
        clock=clock or SystemClock(),
        registry=CollectorRegistry(),
        readiness=dict(readiness or {}),
    )
    # The interactive documentation pages load scripts from other origins; the OpenAPI file is
    # produced by `just generate` instead.
    app = FastAPI(title=f"DataLab {service}", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.datalab = state
    app.add_exception_handler(errors.DataLabError, _datalab_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(HTTPException, _http_error)
    app.add_middleware(LimitsMiddleware)
    app.add_middleware(RequestMiddleware, state=state)

    @app.get("/healthz", include_in_schema=False)
    async def healthz() -> Health:
        return Health(status="ok")

    @app.get("/readyz", include_in_schema=False)
    async def readyz() -> JSONResponse:
        results: dict[str, Literal["ok", "failed"]] = {}
        for name, check in state.readiness.items():
            try:
                results[name] = "ok" if await check() else "failed"
            except Exception as error:  # a failing check means not ready
                log.warning(
                    "health.check_failed",
                    "Readiness check raised",
                    check=name,
                    exception_type=type(error).__qualname__,
                )
                results[name] = "failed"
        ready = all(result == "ok" for result in results.values())
        body = Readiness(status="ready" if ready else "not_ready", checks=results)
        return JSONResponse(body.model_dump(), status_code=200 if ready else 503)

    return app


def metrics_app(app: FastAPI) -> ASGIApp:
    """The Prometheus endpoint of `app`, to serve on the internal metrics port."""
    state: ServiceState = app.state.datalab
    return make_asgi_app(registry=state.registry)
