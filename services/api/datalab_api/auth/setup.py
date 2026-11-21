# SPDX-License-Identifier: AGPL-3.0-or-later
"""The auth module's configuration from the API service's settings (deployment.md,
"Configuration", Authentication; ADR-0013)."""

import ssl
from datetime import timedelta
from typing import Final

# datalab: internal-network — the identity server and Valkey of the deployment
import httpx
from datalab_common import tls
from datalab_common.clock import Clock
from datalab_common.config import SecretValue
from datalab_common.database import Database
from datalab_common.keyvalue import KeyValueStore
from datalab_common.ratelimit import RateLimiter
from valkey.asyncio import Valkey

from datalab_api.auth.limits import Rates
from datalab_api.auth.oidc import DISCOVERY_PATH, Provider
from datalab_api.auth.routes import Authentication
from datalab_api.auth.sessions import Lifetimes
from datalab_api.settings import ApiSettings

CLIENT_CREDENTIAL_FILE: Final = "oidc_client_secret"
BUNDLED_REALM: Final = "/auth/realms/datalab"
# The bundled identity server, inside the internal network (deployment.md, `keycloak`).
BUNDLED_BACK_CHANNEL: Final = "https://keycloak:8443" + BUNDLED_REALM
AUTHORITY: Final = "tls/ca.pem"
TIMEOUT_SECONDS: Final = 10.0
# Valkey, inside the internal network (deployment.md, `valkey`): TLS 1.3 with the API's
# certificate, and the password of the secret `valkey_password`.
VALKEY_HOST: Final = "valkey"
VALKEY_PORT: Final = 6379
VALKEY_CREDENTIAL_FILE: Final = "valkey_password"
# A Valkey that does not answer must not hold requests: the limits are relaxed instead.
VALKEY_TIMEOUT_SECONDS: Final = 0.5


def bundled_issuer(settings: ApiSettings) -> bool:
    """Whether DataLab signs in with the bundled realm: no other issuer is configured."""
    return settings.bundled_identity and not settings.oidc_issuer


def http_client(settings: ApiSettings) -> httpx.AsyncClient:
    """The client of the issuer's back channel: the bundled server is trusted through the
    installation's authority; another issuer through the system's authorities."""
    if bundled_issuer(settings):
        trust = ssl.create_default_context(cafile=settings.secrets_path / AUTHORITY)
    else:
        trust = ssl.create_default_context()
    return httpx.AsyncClient(verify=trust, timeout=TIMEOUT_SECONDS, follow_redirects=False)


def valkey_client(settings: ApiSettings, password: SecretValue) -> Valkey:
    found = tls.files(settings.secrets_path)
    return Valkey(
        host=VALKEY_HOST,
        port=VALKEY_PORT,
        password=password.reveal(),
        ssl=settings.internal_tls,
        ssl_ca_certs=str(found.authority),
        ssl_certfile=str(found.certificate),
        ssl_keyfile=str(found.key),
        ssl_cert_reqs="required",
        ssl_check_hostname=True,
        ssl_min_version=ssl.TLSVersion.TLSv1_3,
        socket_timeout=VALKEY_TIMEOUT_SECONDS,
        socket_connect_timeout=VALKEY_TIMEOUT_SECONDS,
    )


def rate_limiter(client: Valkey, clock: Clock) -> RateLimiter:
    return RateLimiter(KeyValueStore(client, "rate_limit"), clock)


def authentication(
    settings: ApiSettings,
    database: Database,
    clock: Clock,
    client_secret: SecretValue,
    http: httpx.AsyncClient,
    limiter: RateLimiter | None = None,
) -> Authentication:
    origin = f"https://{settings.hostname}"
    issuer = settings.oidc_issuer or origin + BUNDLED_REALM
    bundled = bundled_issuer(settings)
    discovery = (BUNDLED_BACK_CHANNEL if bundled else issuer.rstrip("/")) + DISCOVERY_PATH
    provider = Provider(
        issuer=issuer,
        discovery=discovery,
        client_id=settings.oidc_client_id,
        client_secret=client_secret,
        redirect_uri=origin + "/api/v1/auth/callback",
        groups_claim=settings.oidc_groups_claim,
        http=http,
        now=lambda: clock.now().timestamp(),
    )
    return Authentication(
        database=database,
        provider=provider,
        clock=clock,
        lifetimes=Lifetimes(
            idle=timedelta(minutes=settings.session_idle_minutes),
            maximum=timedelta(hours=settings.session_max_hours),
        ),
        origin=origin,
        method="local" if bundled else "federated",
        limiter=limiter,
        rates=Rates.per_minute(
            sign_in=settings.rate_limit_sign_in,
            api_token=settings.rate_limit_token,
            session=settings.rate_limit_session,
        ),
    )
