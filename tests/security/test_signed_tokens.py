# SPDX-License-Identifier: AGPL-3.0-or-later
"""DataLab-issued signed tokens (WP-M1-08; authentication.md, "Tokens"; #43).

Unit tests of the common issue-and-verify functions: every way a token can be wrong is refused,
whatever the token says about itself.
"""

import base64
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Final

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.rsa import generate_private_key
from datalab_api.auth import signed

ISSUER: Final = "https://datalab.example"
NOW: Final = datetime(2026, 11, 21, 9, 30, tzinfo=UTC)


@pytest.fixture
def keys() -> signed.SigningKeys:
    return signed.SigningKeys(Ed25519PrivateKey.generate())


def issue(keys: signed.SigningKeys, **given: object) -> str:
    wanted: dict[str, object] = {
        "issuer": ISSUER,
        "audience": "sync",
        "subject": "user-1",
        "lifetime": timedelta(minutes=5),
        "now": NOW,
        "bindings": {"document_id": "doc-1", "access": "write"},
    }
    wanted.update(given)
    return signed.issue(keys, **wanted)  # type: ignore[arg-type]


def refused(keys: signed.SigningKeys, token: str, **given: object) -> str:
    wanted: dict[str, object] = {"issuer": ISSUER, "audience": "sync", "now": NOW}
    wanted.update(given)
    with pytest.raises(signed.SignedTokenError) as error:
        signed.verify(keys, token, **wanted)  # type: ignore[arg-type]
    return error.value.reason


def parts(token: str) -> tuple[dict[str, object], dict[str, object], str]:
    header, payload, signature = token.split(".")

    def decoded(part: str) -> dict[str, object]:
        loaded: dict[str, object] = json.loads(
            base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))
        )
        return loaded

    return decoded(header), decoded(payload), signature


def encoded(value: dict[str, object]) -> str:
    return base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b"=").decode()


@pytest.mark.req("FR-WS-007")
def test_a_token_is_verified_with_its_claims_and_bindings(keys: signed.SigningKeys) -> None:
    claims = signed.verify(keys, issue(keys), issuer=ISSUER, audience="sync", now=NOW)
    assert claims.subject == "user-1"
    assert claims.audience == "sync"
    assert claims.issued_at == NOW
    assert claims.expires_at == NOW + timedelta(minutes=5)
    assert dict(claims.bindings) == {"document_id": "doc-1", "access": "write"}


def test_every_token_has_its_own_identifier(keys: signed.SigningKeys) -> None:
    first = signed.verify(keys, issue(keys), issuer=ISSUER, audience="sync", now=NOW)
    second = signed.verify(keys, issue(keys), issuer=ISSUER, audience="sync", now=NOW)
    assert first.token_id != second.token_id


@pytest.mark.req("NFR-SEC-003")
def test_a_token_signed_by_another_key_is_refused(keys: signed.SigningKeys) -> None:
    other = signed.SigningKeys(Ed25519PrivateKey.generate())
    assert refused(keys, issue(other)) == "key"
    # The same, naming the accepted key: the signature does not match it.
    header, payload, _ = parts(issue(keys))
    forged = jwt.encode(payload, other.current, algorithm="EdDSA", headers={"kid": header["kid"]})
    assert refused(keys, forged) == "signature"


@pytest.mark.req("NFR-SEC-003")
def test_a_token_for_another_audience_is_refused(keys: signed.SigningKeys) -> None:
    assert refused(keys, issue(keys, audience="kernels")) == "audience"


def test_a_token_with_a_list_of_audiences_is_refused(keys: signed.SigningKeys) -> None:
    header, payload, _ = parts(issue(keys))
    payload["aud"] = ["sync", "kernels"]
    token = jwt.encode(payload, keys.current, algorithm="EdDSA", headers={"kid": header["kid"]})
    assert refused(keys, token) == "audience"


def test_a_token_from_another_issuer_is_refused(keys: signed.SigningKeys) -> None:
    assert refused(keys, issue(keys, issuer="https://elsewhere.example")) == "issuer"


@pytest.mark.req("FR-WS-007")
def test_an_expired_token_is_refused_from_its_expiry_on(keys: signed.SigningKeys) -> None:
    token = issue(keys)
    expiry = NOW + timedelta(minutes=5)
    signed.verify(keys, token, issuer=ISSUER, audience="sync", now=expiry - timedelta(seconds=1))
    assert refused(keys, token, now=expiry) == "expired"
    assert refused(keys, token, now=expiry + timedelta(days=1)) == "expired"


@pytest.mark.req("NFR-SEC-003")
def test_an_altered_payload_is_refused(keys: signed.SigningKeys) -> None:
    header, payload, signature = parts(issue(keys))
    payload["access"] = "admin"
    altered = ".".join([encoded(header), encoded(payload), signature])
    assert refused(keys, altered) == "signature"


@pytest.mark.parametrize(
    "token",
    [
        "",
        "not a token",
        "a.b.c",
        "x" * 9000,
        jwt.encode({"sub": "user-1"}, "s" * 32, algorithm="HS256"),
        encoded({"alg": "none", "typ": "JWT"}) + "." + encoded({"sub": "user-1"}) + ".",
    ],
    ids=["empty", "text", "three parts", "too long", "shared secret", "no signature"],
)
def test_a_token_of_another_form_is_refused(keys: signed.SigningKeys, token: str) -> None:
    assert refused(keys, token) == "malformed"


def test_the_algorithm_is_never_read_from_the_token(keys: signed.SigningKeys) -> None:
    """A token that names HS256 and is signed with the public key as a shared secret."""
    public = keys.current.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    header, payload, _ = parts(issue(keys))
    token = jwt.encode(payload, public, algorithm="HS256", headers={"kid": header["kid"]})
    assert refused(keys, token) == "malformed"


@pytest.mark.parametrize("missing", ["iss", "aud", "sub", "iat", "exp", "jti"])
def test_a_token_without_a_required_claim_is_refused(
    keys: signed.SigningKeys, missing: str
) -> None:
    header, payload, _ = parts(issue(keys))
    del payload[missing]
    token = jwt.encode(payload, keys.current, algorithm="EdDSA", headers={"kid": header["kid"]})
    assert refused(keys, token) in {"malformed", "audience", "issuer"}


def test_a_token_with_an_unusable_claim_is_refused(keys: signed.SigningKeys) -> None:
    header, payload, _ = parts(issue(keys))
    for claim, value in (("jti", "not a uuid"), ("sub", 7)):
        changed = {**payload, claim: value}
        token = jwt.encode(changed, keys.current, algorithm="EdDSA", headers={"kid": header["kid"]})
        assert refused(keys, token) == "malformed"


def test_during_a_rotation_the_previous_key_is_still_accepted() -> None:
    old = signed.SigningKeys(Ed25519PrivateKey.generate())
    token = issue(old)
    rotated = signed.SigningKeys(Ed25519PrivateKey.generate(), old.current.public_key())
    assert signed.verify(rotated, token, issuer=ISSUER, audience="sync", now=NOW).subject
    # New tokens are signed by the new key only.
    assert refused(old, issue(rotated)) == "key"
    # Once the previous key is gone, its tokens are refused.
    done = signed.SigningKeys(rotated.current)
    assert refused(done, token) == "key"


@pytest.mark.parametrize(
    "given",
    [
        {"lifetime": timedelta(0)},
        {"lifetime": timedelta(minutes=15, seconds=1)},
        {"audience": "everything"},
        {"bindings": {"sub": "someone else"}},
        {"bindings": {"exp": 9999999999}},
    ],
    ids=["no lifetime", "too long", "unknown audience", "binding as subject", "binding as expiry"],
)
def test_a_token_outside_the_rules_is_not_issued(
    keys: signed.SigningKeys, given: dict[str, object]
) -> None:
    with pytest.raises(ValueError):
        issue(keys, **given)


def test_fifteen_minutes_is_the_longest_lifetime(keys: signed.SigningKeys) -> None:
    token = issue(keys, lifetime=timedelta(minutes=15))
    claims = signed.verify(keys, token, issuer=ISSUER, audience="sync", now=NOW)
    assert claims.expires_at - claims.issued_at == timedelta(minutes=15)


# --- The key files ---------------------------------------------------------------------------


def write_key(path: Path, key: object, mode: int = 0o400) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        key.private_bytes(  # type: ignore[attr-defined]
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    path.chmod(mode)


def test_the_keys_are_loaded_from_the_secrets_volume(tmp_path: Path) -> None:
    current, previous = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    write_key(tmp_path / signed.CURRENT_FILE, current)
    loaded = signed.SigningKeys.load(tmp_path)
    assert loaded.previous is None
    token = issue(loaded)
    write_key(tmp_path / signed.PREVIOUS_FILE, previous)
    rotated = signed.SigningKeys.load(tmp_path)
    assert len(rotated.accepted) == 2
    assert signed.verify(rotated, token, issuer=ISSUER, audience="sync", now=NOW)
    assert "PRIVATE" not in repr(rotated) and signed.key_id(current.public_key()) in repr(rotated)


def test_an_unusable_key_file_is_refused(tmp_path: Path) -> None:
    path = tmp_path / signed.CURRENT_FILE
    with pytest.raises(signed.SigningKeyError, match="cannot be read"):
        signed.SigningKeys.load(tmp_path)
    write_key(path, Ed25519PrivateKey.generate(), mode=0o644)
    with pytest.raises(signed.SigningKeyError, match="readable by others"):
        signed.SigningKeys.load(tmp_path)
    path.chmod(0o600)
    path.write_bytes(b"not a key")
    with pytest.raises(signed.SigningKeyError, match="not a PEM key"):
        signed.SigningKeys.load(tmp_path)
    write_key(path, generate_private_key(public_exponent=65537, key_size=2048), mode=0o600)
    with pytest.raises(signed.SigningKeyError, match="not an Ed25519 key"):
        signed.SigningKeys.load(tmp_path)


@pytest.mark.parametrize(
    "change",
    [{"iat": int(NOW.timestamp()) + 60}, {"exp": int(NOW.timestamp()) + 16 * 60}],
    ids=["issued in the future", "longer than 15 minutes"],
)
def test_a_token_this_server_could_not_have_issued_is_refused(
    keys: signed.SigningKeys, change: dict[str, int]
) -> None:
    header, payload, _ = parts(issue(keys))
    token = jwt.encode(
        {**payload, **change}, keys.current, algorithm="EdDSA", headers={"kid": header["kid"]}
    )
    assert refused(keys, token) == "malformed"
