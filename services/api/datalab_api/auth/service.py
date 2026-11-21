# SPDX-License-Identifier: AGPL-3.0-or-later
"""The auth module's surface for the rest of the API service (repository.md, "Module
boundaries"): its router, its configuration, and the signed-in user of a request."""

from datalab_api.auth.profile import router as profile_router
from datalab_api.auth.routes import (
    AnyCaller,
    Authentication,
    Caller,
    RecentUser,
    SignedIn,
    User,
    caller,
    recently_authenticated,
    router,
    signed_in,
)
from datalab_api.auth.setup import CLIENT_CREDENTIAL_FILE, authentication, http_client
from datalab_api.auth.token_routes import router as token_router

__all__ = [
    "CLIENT_CREDENTIAL_FILE",
    "AnyCaller",
    "Authentication",
    "Caller",
    "RecentUser",
    "SignedIn",
    "User",
    "authentication",
    "caller",
    "http_client",
    "profile_router",
    "recently_authenticated",
    "router",
    "signed_in",
    "token_router",
]
