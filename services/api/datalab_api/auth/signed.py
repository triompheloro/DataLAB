# SPDX-License-Identifier: AGPL-3.0-or-later
"""DataLab-issued signed tokens (authentication.md, "Tokens", signed tokens; #43).

The common issue-and-verify functions of the document, kernel, sandbox and embed tokens, which
their own work packages add.

- **Form:** a JSON Web Token in compact form, signed with Ed25519 (`EdDSA`). The verifier accepts
  that algorithm only; it never reads the algorithm from the token to choose how to verify.
- **Claims:** `iss` (the server's origin), `aud` (the one endpoint family that accepts it), `sub`,
  `iat`, `exp`, `jti`, and the token kind's bindings. All are required.
- **Keys:** `keys/token_signing.pem` on the secrets volume signs; `keys/token_signing.previous.pem`,
  while it exists, is still accepted (the rotation of secrets-and-crypto.md keeps it 15 minutes).
  Each token names its key (`kid`), a digest of the public key.
- **Time:** the service's clock decides expiry, with no leeway: issuer and verifier are the same
  server.
"""

import hashlib
import stat
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final, Literal

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

ALGORITHM: Final = "EdDSA"
CURRENT_FILE: Final = "keys/token_signing.pem"
PREVIOUS_FILE: Final = "keys/token_signing.previous.pem"
Audience = Literal["sync", "kernels", "sandbox", "embed"]
AUDIENCES: Final[tuple[Audience, ...]] = ("sync", "kernels", "sandbox", "embed")
MAX_LIFETIME: Final = timedelta(minutes=15)
REGISTERED: Final = frozenset({"iss", "aud", "sub", "iat", "exp", "jti", "nbf"})
Reason = Literal["malformed", "key", "signature", "audience", "issuer", "expired"]


class SigningKeyError(Exception):
    """The signing key cannot be used; the service does not start."""


class SignedTokenError(Exception):
    """A token that is not accepted; `reason` is for the audit log, never for the caller."""

    def __init__(self, reason: Reason) -> None:
        super().__init__(reason)
        self.reason: Reason = reason


def key_id(public: Ed25519PublicKey) -> str:
    raw = public.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return hashlib.sha256(b"datalab signing key id\x00" + raw).hexdigest()[:16]


def _read(path: Path) -> Ed25519PrivateKey:
    try:
        status = path.stat()
        material = path.read_bytes()
    except OSError:
        raise SigningKeyError(f"the token signing key {path.name} cannot be read") from None
    if not stat.S_ISREG(status.st_mode) or status.st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise SigningKeyError(f"the token signing key {path.name} is readable by others")
    try:
        key = serialization.load_pem_private_key(material, password=None)
    except ValueError:
        raise SigningKeyError(f"the token signing key {path.name} is not a PEM key") from None
    if not isinstance(key, Ed25519PrivateKey):
        raise SigningKeyError(f"the token signing key {path.name} is not an Ed25519 key")
    return key


@dataclass(frozen=True)
class SigningKeys:
    """The key that signs and the keys that verify, by identifier."""

    current: Ed25519PrivateKey
    previous: Ed25519PublicKey | None = None
    accepted: dict[str, Ed25519PublicKey] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        keys = [self.current.public_key()] + ([self.previous] if self.previous else [])
        object.__setattr__(self, "accepted", {key_id(key): key for key in keys})

    def __repr__(self) -> str:
        return f"SigningKeys(current={key_id(self.current.public_key())!r})"

    @classmethod
    def load(cls, secrets_path: Path) -> SigningKeys:
        previous = secrets_path / PREVIOUS_FILE
        return cls(
            _read(secrets_path / CURRENT_FILE),
            _read(previous).public_key() if previous.exists() else None,
        )


@dataclass(frozen=True)
class Claims:
    issuer: str
    audience: Audience
    subject: str
    token_id: uuid.UUID
    issued_at: datetime
    expires_at: datetime
    bindings: Mapping[str, Any]


def issue(
    keys: SigningKeys,
    *,
    issuer: str,
    audience: Audience,
    subject: str,
    lifetime: timedelta,
    now: datetime,
    bindings: Mapping[str, str | int | bool] | None = None,
) -> str:
    """A token for `audience`, valid for `lifetime` (at most 15 minutes) from `now`."""
    if audience not in AUDIENCES:
        raise ValueError("unknown audience")
    if not timedelta(0) < lifetime <= MAX_LIFETIME:
        raise ValueError("a signed token lives from 1 second to 15 minutes")
    given = dict(bindings or {})
    if REGISTERED.intersection(given):
        raise ValueError("a binding cannot replace a registered claim")
    issued = int(now.timestamp())
    payload = {
        **given,
        "iss": issuer,
        "aud": audience,
        "sub": subject,
        "iat": issued,
        "exp": issued + int(lifetime.total_seconds()),
        "jti": str(uuid.uuid4()),
    }
    kid = key_id(keys.current.public_key())
    return jwt.encode(payload, keys.current, algorithm=ALGORITHM, headers={"kid": kid})


def _signed_payload(keys: SigningKeys, token: str) -> dict[str, Any]:
    """The payload of a token signed by an accepted key, its required claims present."""
    if len(token) > 8192:
        raise SignedTokenError("malformed")
    try:
        header = jwt.get_unverified_header(token)
    except jwt.DecodeError:
        raise SignedTokenError("malformed") from None
    if header.get("alg") != ALGORITHM:
        raise SignedTokenError("malformed")
    public = keys.accepted.get(str(header.get("kid")))
    if public is None:
        raise SignedTokenError("key")
    try:
        return jwt.decode(
            token,
            public,
            algorithms=[ALGORITHM],
            options={
                # PyJWT also refuses a `sub` that is not a string.
                "require": ["iss", "aud", "sub", "iat", "exp", "jti"],
                # Audience, issuer and time are checked by `verify`, against the service's clock.
                "verify_exp": False,
                "verify_iat": False,
                "verify_nbf": False,
                "verify_aud": False,
                "verify_iss": False,
            },
        )
    except jwt.InvalidSignatureError:
        raise SignedTokenError("signature") from None
    except jwt.InvalidTokenError:
        raise SignedTokenError("malformed") from None


def verify(
    keys: SigningKeys, token: str, *, issuer: str, audience: Audience, now: datetime
) -> Claims:
    """The claims of a token issued for `audience`; SignedTokenError for anything else."""
    payload = _signed_payload(keys, token)
    if payload["aud"] != audience:  # one audience, as a string: never a list
        raise SignedTokenError("audience")
    if payload["iss"] != issuer:
        raise SignedTokenError("issuer")
    try:
        expires = datetime.fromtimestamp(payload["exp"], UTC)
        issued = datetime.fromtimestamp(payload["iat"], UTC)
        token_id = uuid.UUID(payload["jti"])
    except TypeError, ValueError, OverflowError, AttributeError:
        raise SignedTokenError("malformed") from None
    if expires <= now:
        raise SignedTokenError("expired")
    # Only this server signs; a token it could not have issued is refused all the same.
    if issued > now or expires - issued > MAX_LIFETIME:
        raise SignedTokenError("malformed")
    return Claims(
        issuer=payload["iss"],
        audience=audience,
        subject=payload["sub"],
        token_id=token_id,
        issued_at=issued,
        expires_at=expires,
        bindings={name: value for name, value in payload.items() if name not in REGISTERED},
    )
