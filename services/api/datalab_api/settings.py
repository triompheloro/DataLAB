# SPDX-License-Identifier: AGPL-3.0-or-later
"""Settings of the API service (deployment.md, "Configuration")."""

import re
from dataclasses import dataclass, field
from pathlib import Path

from datalab_common import egress
from datalab_common.config import (
    ConfigurationError,
    InvalidValueError,
    ServiceSettings,
    absolute_path,
    env,
    port,
)

HOST_NAME = re.compile(
    r"([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)*[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
)
ISSUER = re.compile(r"https://[A-Za-z0-9.-]+(:\d{1,5})?(/[A-Za-z0-9._~/%-]*)?")
IDENTIFIER = re.compile(r"[A-Za-z0-9._:-]{1,255}")
ADDRESS = re.compile(r"https://[A-Za-z0-9.-]+(:\d{1,5})?")
IMAGE_DIGEST = re.compile(r"([a-z0-9][a-z0-9./_:-]{0,200}@)?sha256:[0-9a-f]{64}")
IMAGE_ROLES = ("base", "parser")


def host_name(raw: str) -> str:
    """Lower case: browsers send the `Origin` header in lower case (RFC 6454)."""
    if raw and not HOST_NAME.fullmatch(raw):
        raise InvalidValueError("must be a host name")
    return raw.lower()


def true_false(raw: str) -> bool:
    if raw.lower() not in {"true", "false"}:
        raise InvalidValueError("must be true or false")
    return raw.lower() == "true"


def issuer(raw: str) -> str:
    """Kept exactly as written: an identity token's `iss` must be identical to it (OpenID
    Connect Discovery 1.0, 4.3), trailing slash included."""
    if raw and not ISSUER.fullmatch(raw):
        raise InvalidValueError("must be one https:// address")
    return raw


def identifier(raw: str) -> str:
    if not IDENTIFIER.fullmatch(raw):
        raise InvalidValueError("must be letters, digits and . _ : -")
    return raw


def minutes(raw: str) -> int:
    if not (raw.isascii() and raw.isdigit()) or not 1 <= int(raw) <= 7 * 24 * 60:
        raise InvalidValueError("must be a number of minutes from 1 to 10080")
    return int(raw)


def hours(raw: str) -> int:
    if not (raw.isascii() and raw.isdigit()) or not 1 <= int(raw) <= 90 * 24:
        raise InvalidValueError("must be a number of hours from 1 to 2160")
    return int(raw)


def days(raw: str) -> int:
    if not (raw.isascii() and raw.isdigit()) or not 1 <= int(raw) <= 3650:
        raise InvalidValueError("must be a number of days from 1 to 3650")
    return int(raw)


def egress_allow(raw: str) -> tuple[egress.Destination, ...]:
    try:
        return egress.parse_operator_list(raw)
    except ValueError:
        raise InvalidValueError(
            "must be purpose=host:port entries separated by commas (purpose: data_source, "
            "webhook, mail, package_index or single_sign_on)"
        ) from None


def launcher_address(raw: str) -> str:
    if not ADDRESS.fullmatch(raw):
        raise InvalidValueError("must be one https:// address")
    return raw


def sandbox_images(raw: str) -> tuple[tuple[str, str], ...]:
    """`base=<reference>,parser=<reference>`: each reference ends with a sha256 digest."""
    found: dict[str, str] = {}
    for item in filter(None, (part.strip() for part in raw.split(","))):
        role, _, reference = item.partition("=")
        if role not in IMAGE_ROLES or role in found or not IMAGE_DIGEST.fullmatch(reference):
            raise InvalidValueError("must be base=<digest>,parser=<digest>, each image by digest")
        found[role] = reference
    return tuple(sorted(found.items()))


def byte_count(raw: str) -> int:
    if not (raw.isascii() and raw.isdigit()) or not 1 <= int(raw) <= 1024**4:
        raise InvalidValueError("must be a number of bytes from 1 to 1099511627776")
    return int(raw)


def per_minute(raw: str) -> int:
    if not (raw.isascii() and raw.isdigit()) or not 1 <= int(raw) <= 1_000_000:
        raise InvalidValueError("must be a number of requests from 1 to 1000000")
    return int(raw)


@dataclass(frozen=True, slots=True)
class ApiSettings(ServiceSettings):
    storage_path: Path = field(
        metadata=env(
            "DL_STORAGE_PATH",
            parse=absolute_path,
            default="/var/lib/datalab/storage",
            doc="Root of the file storage volume (extracts, uploads, models, outputs)",
        )
    )
    audit_anchor_path: Path = field(
        metadata=env(
            "DL_AUDIT_ANCHOR_PATH",
            parse=absolute_path,
            default="/var/lib/datalab/audit",
            doc="Folder of the audit anchor: the latest checkpoint, kept outside the database",
        )
    )
    hostname: str = field(
        metadata=env(
            "DL_HOSTNAME",
            parse=host_name,
            default="",
            doc="Public host name of the server; written by `datalab install`",
        )
    )
    bundled_identity: bool = field(
        metadata=env(
            "DL_AUTH_BUNDLED_IDP",
            parse=true_false,
            default="true",
            doc="true: run the bundled identity server (Keycloak) with the datalab realm; false: "
            "use only the provider of DL_OIDC_ISSUER",
        )
    )
    oidc_issuer: str = field(
        metadata=env(
            "DL_OIDC_ISSUER",
            parse=issuer,
            default="",
            doc="OpenID Connect issuer DataLab signs in with; empty means the bundled realm, "
            "https://<DL_HOSTNAME>/auth/realms/datalab",
        )
    )
    oidc_client_id: str = field(
        metadata=env(
            "DL_OIDC_CLIENT_ID",
            parse=identifier,
            default="datalab",
            doc="Client identifier of the API service at the issuer",
        )
    )
    oidc_groups_claim: str = field(
        metadata=env(
            "DL_OIDC_GROUPS_CLAIM",
            parse=identifier,
            default="groups",
            doc="Claim of the identity token that lists the user's groups",
        )
    )
    session_idle_minutes: int = field(
        metadata=env(
            "DL_SESSION_IDLE_MINUTES",
            parse=minutes,
            default="480",
            doc="Minutes without a request after which a session ends",
        )
    )
    session_max_hours: int = field(
        metadata=env(
            "DL_SESSION_MAX_HOURS",
            parse=hours,
            default="168",
            doc="Hours after sign-in after which a session ends, however active",
        )
    )
    egress_allow: tuple[egress.Destination, ...] = field(
        metadata=env(
            "DL_EGRESS_ALLOW",
            parse=egress_allow,
            default="",
            doc="Outgoing destinations the operator allows, as purpose=host:port entries separated "
            "by commas; platform administrators add others (NFR-SEC-022)",
        )
    )
    recycle_bin_days: int = field(
        metadata=env(
            "DL_RECYCLE_BIN_DAYS",
            parse=days,
            default="30",
            doc="Days a deleted object stays in its workspace's recycle bin before it is purged",
        )
    )
    rate_limit_sign_in: int = field(
        metadata=env(
            "DL_RATE_LIMIT_SIGN_IN",
            parse=per_minute,
            default="10",
            doc="Sign-in requests a minute from one address",
        )
    )
    rate_limit_token: int = field(
        metadata=env(
            "DL_RATE_LIMIT_TOKEN",
            parse=per_minute,
            default="600",
            doc="Requests a minute with one personal API token",
        )
    )
    rate_limit_session: int = field(
        metadata=env(
            "DL_RATE_LIMIT_SESSION",
            parse=per_minute,
            default="1200",
            doc="Requests a minute with the sessions of one user",
        )
    )
    upload_max_bytes: int = field(
        metadata=env(
            "DL_UPLOAD_MAX_BYTES",
            parse=byte_count,
            default="5368709120",
            doc="The largest file a user may upload, in bytes (FR-PREP-001); 5 GiB by default",
        )
    )
    sandbox_port: int = field(
        metadata=env(
            "DL_SANDBOX_PORT",
            parse=port,
            default="8090",
            doc="Port of the sandbox listener, which only sandboxes reach, on their own networks; "
            "the same as DL_LAUNCHER_LISTENER_PORT",
        )
    )
    launcher_url: str = field(
        metadata=env(
            "DL_LAUNCHER_URL",
            parse=launcher_address,
            default="https://launcher:8000",
            doc="Address of the sandbox launcher, called over mutual TLS",
        )
    )
    launcher_images: tuple[tuple[str, str], ...] = field(
        metadata=env(
            "DL_LAUNCHER_IMAGES",
            parse=sandbox_images,
            default="",
            doc="The installation's sandbox images, by digest: base=<digest>,parser=<digest>",
        )
    )

    def __post_init__(self) -> None:
        ServiceSettings.__post_init__(self)
        if self.sandbox_port in (self.http_port, self.metrics_port):
            raise ConfigurationError(
                ["DL_SANDBOX_PORT: must differ from DL_HTTP_PORT and DL_METRICS_PORT"]
            )
