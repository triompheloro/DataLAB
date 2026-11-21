# SPDX-License-Identifier: AGPL-3.0-or-later
"""The auth module's surface for the rest of the API service (repository.md, "Module
boundaries"): its router, its configuration, and the signed-in user of a request."""

from datalab_api.auth import signed
from datalab_api.auth.accounts import (
    ADMIN_CREDENTIAL_FILE,
    AccountExistsError,
    Accounts,
    AccountsUnavailableError,
    BundledAccounts,
    temporary_password,
)
from datalab_api.auth.limits import RateLimitHeaders
from datalab_api.auth.profile import router as profile_router
from datalab_api.auth.routes import (
    AnyCaller,
    Authentication,
    Caller,
    Context,
    RecentUser,
    SignedIn,
    User,
    caller,
    recently_authenticated,
    router,
    session_ended,
    session_ended_event,
    signed_in,
)
from datalab_api.auth.setup import (
    CLIENT_CREDENTIAL_FILE,
    VALKEY_CREDENTIAL_FILE,
    authentication,
    bundled_issuer,
    http_client,
    rate_limiter,
    valkey_client,
)
from datalab_api.auth.token_routes import router as token_router

__all__ = [
    "ADMIN_CREDENTIAL_FILE",
    "CLIENT_CREDENTIAL_FILE",
    "VALKEY_CREDENTIAL_FILE",
    "AccountExistsError",
    "Accounts",
    "AccountsUnavailableError",
    "AnyCaller",
    "Authentication",
    "BundledAccounts",
    "Caller",
    "Context",
    "RateLimitHeaders",
    "RecentUser",
    "SignedIn",
    "User",
    "authentication",
    "bundled_issuer",
    "caller",
    "http_client",
    "profile_router",
    "rate_limiter",
    "recently_authenticated",
    "router",
    "session_ended",
    "session_ended_event",
    "signed",
    "signed_in",
    "temporary_password",
    "token_router",
    "valkey_client",
]
