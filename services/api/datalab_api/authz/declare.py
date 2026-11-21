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
from starlette.routing import BaseRoute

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


def _routes(routes: list[BaseRoute]) -> list[APIRoute]:
    found: list[APIRoute] = []
    for route in routes:
        if isinstance(route, APIRoute):
            found.append(route)
        # A router included into another (FastAPI keeps the router it was given).
        elif (inner := getattr(route, "original_router", None)) is not None:
            found += _routes(inner.routes)
    return found


def declared(app: FastAPI) -> dict[tuple[str, str], tuple[str, str | None]]:
    """Each API operation (method, path) with its requirement and token scope."""
    found: dict[tuple[str, str], tuple[str, str | None]] = {}
    for route in _routes(app.router.routes):
        if not route.path.startswith(API_PREFIX):
            continue
        extra = route.openapi_extra or {}
        for method in sorted(route.methods or ()):
            if REQUIRES in extra:
                scope = extra.get(SCOPE)
                found[(method, route.path)] = (extra[REQUIRES], None if scope == "none" else scope)
    return found


def check_declared(app: FastAPI) -> None:
    """Refuse an application with an API route that declares nothing."""
    missing = sorted(
        f"{method} {route.path}"
        for route in _routes(app.router.routes)
        if route.path.startswith(API_PREFIX) and REQUIRES not in (route.openapi_extra or {})
        for method in route.methods or ()
    )
    if missing:
        raise UndeclaredRouteError("routes without a declared requirement: " + ", ".join(missing))
