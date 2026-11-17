# SPDX-License-Identifier: AGPL-3.0-or-later
"""The auth module's surface for the rest of the API service (repository.md, "Module
boundaries"): its router, its configuration, and the signed-in user of a request."""

from datalab_api.auth.profile import router as profile_router
from datalab_api.auth.routes import (
    Authentication,
    RecentUser,
    SignedIn,
    User,
    recently_authenticated,
    router,
    signed_in,
)
from datalab_api.auth.setup import CLIENT_CREDENTIAL_FILE, authentication, http_client

__all__ = [
    "CLIENT_CREDENTIAL_FILE",
    "Authentication",
    "RecentUser",
    "SignedIn",
    "User",
    "authentication",
    "http_client",
    "profile_router",
    "recently_authenticated",
    "router",
    "signed_in",
]
