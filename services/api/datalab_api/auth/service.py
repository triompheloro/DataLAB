# SPDX-License-Identifier: AGPL-3.0-or-later
"""The auth module's surface for the rest of the API service (repository.md, "Module
boundaries"): its router, its configuration, and the signed-in user of a request."""

from datalab_api.auth.routes import Authentication, SignedIn, User, router, signed_in
from datalab_api.auth.setup import CLIENT_CREDENTIAL_FILE, authentication, http_client

__all__ = [
    "CLIENT_CREDENTIAL_FILE",
    "Authentication",
    "SignedIn",
    "User",
    "authentication",
    "http_client",
    "router",
    "signed_in",
]
