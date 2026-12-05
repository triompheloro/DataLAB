# SPDX-License-Identifier: AGPL-3.0-or-later
"""What each operation of the API requires (resources.md, "Requires"; #49, decision 10).

Every operation under `/api/` declares, in its OpenAPI description, the requirement of the
Requires column of resources.md (`x-datalab-requires`) and the token scope it accepts
(`x-datalab-scope`, `none` when a token is refused) (conventions.md, "Authentication"). The
application does not start while a route declares nothing.
"""

from typing import Any, Final

from fastapi import FastAPI
from fastapi.routing import APIRoute
from starlette.routing import BaseRoute, Mount

from datalab_api.authz.context import Scope

REQUIRES: Final = "x-datalab-requires"
SCOPE: Final = "x-datalab-scope"
API_PREFIX: Final = "/api/"
# The wordings of resources.md's Requires column that the declared operations use so far; a work
# package adding another adds it here with its operations.
REQUIREMENTS: Final = frozenset(
    {
        "—",
        "signed in",
        "signed in, recent authentication to create",
        "member",
        "allowed to create",
        "workspace admin",
        "workspace admin, recent authentication",
        "workspace admin to change",
        "secret.manage",
        "connection.use",
        "platform admin",
        "platform admin to change",
        "view",
        "edit",
        "editor",
        "manage",
        "edit; manage for move, owner and restricted",
        "view on source, editor on target",
        "editor (own) or workspace admin",
        "view (published) / edit (draft, history)",
        "view (read token) / edit (write token)",
        "uploader",
    }
)
SCOPES: Final = frozenset({"read", "write", "run", "admin"})


class UndeclaredRouteError(RuntimeError):
    """A route of the API declares no requirement: the application does not start."""


def requires(requirement: str, *, scope: Scope | None) -> dict[str, Any]:
    """The declaration of an operation, for its route's `openapi_extra`."""
    if requirement not in REQUIREMENTS:
        raise ValueError(f"unknown requirement {requirement!r}")
    if scope is not None and scope not in SCOPES:
        raise ValueError(f"unknown token scope {scope!r}")
    return {REQUIRES: requirement, SCOPE: scope or "none"}


def _routes(routes: list[BaseRoute]) -> list[BaseRoute]:
    found: list[BaseRoute] = []
    for route in routes:
        # A router included into another (FastAPI keeps the router it was given).
        if (inner := getattr(route, "original_router", None)) is not None:
            found += _routes(inner.routes)
        else:
            found.append(route)
    return found


def _in_api(route: BaseRoute) -> bool:
    return str(getattr(route, "path", "")).startswith(API_PREFIX) or (
        isinstance(route, Mount) and API_PREFIX.startswith(route.path + "/")
    )


def declared(app: FastAPI) -> dict[tuple[str, str], tuple[str, str | None]]:
    """Each API operation (method, path) with its requirement and token scope."""
    found: dict[tuple[str, str], tuple[str, str | None]] = {}
    for route in _routes(app.router.routes):
        if not isinstance(route, APIRoute) or not route.path.startswith(API_PREFIX):
            continue
        extra = route.openapi_extra or {}
        for method in sorted(route.methods or ()):
            if REQUIRES in extra:
                scope = extra.get(SCOPE)
                found[(method, route.path)] = (extra[REQUIRES], None if scope == "none" else scope)
    return found


def check_declared(app: FastAPI) -> None:
    """Refuse an application with an API route that declares nothing; a route under `/api/`
    that cannot declare (a WebSocket route, a mount) is refused too."""
    missing: list[str] = []
    for route in _routes(app.router.routes):
        if not _in_api(route):
            continue
        if not isinstance(route, APIRoute):
            missing.append(f"{type(route).__name__} {getattr(route, 'path', '')}")
        elif REQUIRES not in (route.openapi_extra or {}):
            missing += [f"{method} {route.path}" for method in route.methods or ()]
    missing.sort()
    if missing:
        raise UndeclaredRouteError("routes without a declared requirement: " + ", ".join(missing))
