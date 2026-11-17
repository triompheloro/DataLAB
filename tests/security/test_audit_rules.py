# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the audit writer accepts in an entry (WP-M1-10; audit.md, "Entry format"; FR-WS-051)."""

import os
import uuid
from pathlib import Path

import pytest
from datalab_api.audit import service
from datalab_api.audit.schemas import Actor, AuditError, Auth, Entry

pytestmark = pytest.mark.req("FR-WS-051")


def entry(**overrides: object) -> Entry:
    values: dict[str, object] = {
        "event": "key.rotated",
        "actor": Actor.system(),
        "auth": Auth.service(),
    }
    values.update(overrides)
    return Entry(**values)  # type: ignore[arg-type]  # the test's keyword arguments


@pytest.mark.parametrize(
    "details",
    [
        {"step": "rewrapped", "key_count": 3},
        {"key": "master", "key_id": uuid.uuid7()},
        {"key_count": 2.5},
        {"step": True},
        {"key": ["master", "signing"]},
    ],
)
def test_identifiers_counts_durations_and_names_are_accepted(details: dict[str, object]) -> None:
    checked = service._check(entry(details=details))
    assert set(checked) == set(details)


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"outcome": "maybe"}, "outcome"),
        ({"object_type": "Not An Identifier"}, "object type"),
        ({"auth": Auth("api_token")}, "token id"),
        ({"auth": Auth("session", uuid.uuid7())}, "token id"),
        ({"actor": Actor("user")}, "actor id"),
        ({"actor": Actor("system", uuid.uuid7())}, "actor id"),
        ({"details": {"key": [["nested"]]}}, "identifiers, counts"),
        ({"details": {"key_count": float("nan")}}, "identifiers, counts"),
        ({"details": {"key_count": 2**60}}, "identifiers, counts"),
    ],
)
def test_malformed_entries_are_refused(overrides: dict[str, object], message: str) -> None:
    with pytest.raises(AuditError, match=message):
        service._check(entry(**overrides))


def test_every_kind_of_actor_and_method_can_be_named() -> None:
    assert {Actor.system().type, Actor.scheduler().type, Actor.operator().type} == {
        "system",
        "scheduler",
        "operator",
    }
    assert Auth.sandbox_token().method == "sandbox_token"


@pytest.mark.parametrize(
    ("setup", "message"),
    [("missing", "cannot be read"), ("short", "not a 256-bit key"), ("open", "readable by others")],
)
def test_an_unusable_audit_key_is_refused(tmp_path: Path, setup: str, message: str) -> None:
    path = tmp_path / "audit_checkpoint.key"
    if setup != "missing":
        path.write_bytes(os.urandom(16 if setup == "short" else 32))
        path.chmod(0o644 if setup == "open" else 0o400)
    with pytest.raises(AuditError, match=message):
        service.CheckpointKey.load(path)


def test_the_audit_key_never_prints_its_material(tmp_path: Path) -> None:
    path = tmp_path / "audit_checkpoint.key"
    path.write_bytes(bytes(range(32)))
    path.chmod(0o400)
    key = service.CheckpointKey.load(path)
    assert bytes(range(32)).hex() not in f"{key!r} {key}"
    assert key.id in repr(key)


def test_a_source_address_is_an_ip_address() -> None:
    with pytest.raises(AuditError, match="IP address"):
        service._address("gateway.internal")
    assert service._address("::FFFF:10.0.0.1") == "::ffff:10.0.0.1"


@pytest.mark.parametrize("value", ["dlp_" + "a2" * 28, "x" * 40, "key_" + "z" * 34])
def test_values_that_look_random_or_like_tokens_are_refused(value: str) -> None:
    with pytest.raises(AuditError, match="identifiers, counts"):
        service._check(entry(details={"key": value}))
