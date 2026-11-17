# SPDX-License-Identifier: AGPL-3.0-or-later
"""The secrets envelope (WP-M1-09; secrets-and-crypto.md, "Algorithms", "Key hierarchy").

Written before the implementation: these define the behaviour.
"""

import json
import os
import pickle
import random
import uuid
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from datalab_common import envelope
from datalab_common.config import SecretValue
from datalab_common.envelope import (
    DecryptionError,
    Envelope,
    MasterKeyError,
    MasterKeys,
    Scope,
)

WORKSPACE = uuid.UUID("0196f3c2-0000-7000-8000-000000000001")
OTHER_WORKSPACE = uuid.UUID("0196f3c2-0000-7000-8000-000000000002")
RECORD = uuid.UUID("0196f3c2-0000-7000-8000-0000000000aa")
OTHER_RECORD = uuid.UUID("0196f3c2-0000-7000-8000-0000000000bb")
PLANTED = "Planted-Credential-8812"


# Known-answer vectors of the primitive: AES-256-GCM, test cases 13 and 14 of "The Galois/Counter
# Mode of Operation (GCM)", McGrew and Viega, as used by NIST's GCM validation.
def test_the_primitive_matches_the_published_vectors() -> None:
    key, nonce = bytes(32), bytes(12)
    assert AESGCM(key).encrypt(nonce, b"", None).hex() == "530f8afbc74536b9a963b4f1c4cb738b"
    assert AESGCM(key).encrypt(nonce, bytes(16), None).hex() == (
        "cea7403d4d606b6e074ec5d3baf39d18d0d1c8a799996bf0265b98b5d48ab919"
    )


class MemoryKeys:
    """The key store of the envelope, in memory: wrapped data keys by scope and version."""

    def __init__(self) -> None:
        self.rows: dict[tuple[uuid.UUID, int], envelope.WrappedKey] = {}

    async def current(self, scope: Scope) -> envelope.WrappedKey | None:
        found = [row for row in self.rows.values() if row.scope == scope]
        return max(found, key=lambda row: row.version, default=None)

    async def find(self, key_id: uuid.UUID, version: int) -> envelope.WrappedKey | None:
        return self.rows.get((key_id, version))

    async def add(self, wrapped: envelope.WrappedKey) -> None:
        self.rows[(wrapped.key_id, wrapped.version)] = wrapped


def write_master(folder: Path, key_id: str, material: bytes, *, current: bool = True) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{key_id}.key"
    path.write_bytes(material)
    path.chmod(0o400)
    if current:
        (folder / "current").write_text(key_id + "\n", encoding="utf-8")


@pytest.fixture
def masters(tmp_path: Path) -> MasterKeys:
    write_master(tmp_path / "master", "a" * 32, os.urandom(32))
    return MasterKeys.load(tmp_path / "master")


@pytest.fixture
def store() -> MemoryKeys:
    return MemoryKeys()


@pytest.fixture
def sealer(masters: MasterKeys, store: MemoryKeys) -> Envelope:
    return Envelope(masters, store)


pytestmark = [pytest.mark.req("NFR-SEC-002"), pytest.mark.anyio]


async def test_a_value_decrypts_to_itself_for_its_scope_field_and_record(sealer: Envelope) -> None:
    scope = Scope(WORKSPACE)
    blob = await sealer.encrypt(scope, "value_enc", RECORD, SecretValue(PLANTED))
    assert PLANTED.encode() not in blob
    assert (await sealer.decrypt(scope, "value_enc", RECORD, blob)).reveal() == PLANTED


@pytest.mark.req("T-STO-06")
async def test_a_dump_without_the_master_key_reveals_nothing(
    sealer: Envelope, store: MemoryKeys, tmp_path: Path
) -> None:
    blob = await sealer.encrypt(Scope(WORKSPACE), "value_enc", RECORD, SecretValue(PLANTED))
    dump = blob + b"".join(row.blob for row in store.rows.values())
    assert PLANTED.encode() not in dump
    write_master(tmp_path / "other", "b" * 32, os.urandom(32))
    stranger = Envelope(MasterKeys.load(tmp_path / "other"), store)
    with pytest.raises(DecryptionError):
        await stranger.decrypt(Scope(WORKSPACE), "value_enc", RECORD, blob)


@pytest.mark.parametrize(
    ("scope", "field", "record"),
    [
        (Scope(WORKSPACE), "value_enc", OTHER_RECORD),
        (Scope(OTHER_WORKSPACE), "value_enc", RECORD),
        (Scope(WORKSPACE), "credentials_enc", RECORD),
        (Scope(None), "value_enc", RECORD),
    ],
)
async def test_a_ciphertext_moved_to_another_record_workspace_or_field_fails(
    sealer: Envelope, scope: Scope, field: str, record: uuid.UUID
) -> None:
    blob = await sealer.encrypt(Scope(WORKSPACE), "value_enc", RECORD, SecretValue(PLANTED))
    await sealer.encrypt(scope, field, record, SecretValue("makes the other scope's key"))
    with pytest.raises(DecryptionError) as raised:
        await sealer.decrypt(scope, field, record, blob)
    assert str(raised.value) == "the secret cannot be decrypted"


async def test_any_single_bit_change_fails_without_revealing_anything(sealer: Envelope) -> None:
    scope = Scope(WORKSPACE)
    blob = await sealer.encrypt(scope, "value_enc", RECORD, SecretValue(PLANTED))
    for position in range(len(blob) * 8):
        altered = bytearray(blob)
        altered[position // 8] ^= 1 << (position % 8)
        with pytest.raises(DecryptionError) as raised:
            await sealer.decrypt(scope, "value_enc", RECORD, bytes(altered))
        assert str(raised.value) == "the secret cannot be decrypted"
        assert raised.value.__cause__ is None


@pytest.mark.parametrize("cut", [0, 1, 10, 40])
async def test_a_truncated_ciphertext_fails(sealer: Envelope, cut: int) -> None:
    blob = await sealer.encrypt(Scope(WORKSPACE), "value_enc", RECORD, SecretValue(PLANTED))
    with pytest.raises(DecryptionError):
        await sealer.decrypt(Scope(WORKSPACE), "value_enc", RECORD, blob[:cut])


async def test_round_trip_holds_for_any_value_and_scope(sealer: Envelope) -> None:
    # A fixed seed makes the property test deterministic; nothing here is for security.
    generator = random.Random(20261117)  # noqa: S311
    for _ in range(200):
        length = generator.randrange(0, 300)
        value = "".join(chr(generator.randrange(32, 0x2FFF)) for _ in range(length))
        scope = Scope(generator.choice([None, WORKSPACE, OTHER_WORKSPACE]))
        record = uuid.UUID(int=generator.getrandbits(128))
        field = generator.choice(["value_enc", "credentials_enc"])
        blob = await sealer.encrypt(scope, field, record, SecretValue(value))
        assert (await sealer.decrypt(scope, field, record, blob)).reveal() == value


async def test_the_format_records_its_algorithm_key_and_version(sealer: Envelope) -> None:
    blob = await sealer.encrypt(Scope(WORKSPACE), "value_enc", RECORD, SecretValue(PLANTED))
    header = envelope.read_header(blob)
    assert header.format_version == 1
    assert header.algorithm == envelope.AES_256_GCM
    assert header.key_version == 1
    assert len(header.nonce) == 12
    two = await sealer.encrypt(Scope(WORKSPACE), "value_enc", RECORD, SecretValue(PLANTED))
    assert envelope.read_header(two).nonce != header.nonce
    assert envelope.read_header(two).key_id == header.key_id


# Frozen when the format was made: a change of layout, associated data or algorithm would stop
# existing ciphertexts from decrypting, so it must be a new format version, not an edit.
KNOWN_ENVELOPE = (
    "0101"
    "00000000000000000000000000000001"
    "00000003"
    "000000000000000000000000"
    "7dd9d6acd05843b9f56a3114f311b8ef76656617431f"
)


def test_a_known_value_has_a_known_envelope() -> None:
    """The format, fixed: a key, a nonce and a value give these exact bytes."""
    key = envelope.DataKey(uuid.UUID(int=1), 3, bytes(range(32)))
    blob = envelope.seal(
        SecretValue("secret"), key, Scope(WORKSPACE), "value_enc", RECORD, nonce=bytes(12)
    )
    assert blob.hex() == KNOWN_ENVELOPE
    opened = envelope.open_sealed(
        bytes.fromhex(KNOWN_ENVELOPE), key, Scope(WORKSPACE), "value_enc", RECORD
    )
    assert opened.reveal() == "secret"


async def test_rewrapping_moves_every_key_to_the_new_master_key(
    sealer: Envelope, store: MemoryKeys, masters: MasterKeys, tmp_path: Path
) -> None:
    blob = await sealer.encrypt(Scope(WORKSPACE), "value_enc", RECORD, SecretValue(PLANTED))
    platform = await sealer.encrypt(Scope(None), "value_enc", RECORD, SecretValue(PLANTED))
    folder = tmp_path / "master"
    write_master(folder, "c" * 32, os.urandom(32))
    rotated = MasterKeys.load(folder)
    assert rotated.current.id == "c" * 32
    for row in list(store.rows.values()):
        await store.add(envelope.rewrap(row, rotated))
    assert {row.master_key_id for row in store.rows.values()} == {"c" * 32}
    # The new key alone decrypts everything; the old one alone, nothing.
    (folder / f"{'a' * 32}.key").unlink()
    only_new = Envelope(MasterKeys.load(folder), store)
    assert (await only_new.decrypt(Scope(WORKSPACE), "value_enc", RECORD, blob)).reveal() == PLANTED
    assert (await only_new.decrypt(Scope(None), "value_enc", RECORD, platform)).reveal() == PLANTED
    write_master(tmp_path / "old", "a" * 32, masters.by_id["a" * 32].material)
    only_old = Envelope(MasterKeys.load(tmp_path / "old"), store)
    with pytest.raises(DecryptionError):
        await only_old.decrypt(Scope(WORKSPACE), "value_enc", RECORD, blob)


async def test_rewrapping_a_key_already_on_the_current_master_key_changes_nothing(
    sealer: Envelope, store: MemoryKeys, masters: MasterKeys
) -> None:
    await sealer.encrypt(Scope(WORKSPACE), "value_enc", RECORD, SecretValue(PLANTED))
    (row,) = store.rows.values()
    assert envelope.rewrap(row, masters) is row


@pytest.mark.req("T-STO-06")
@pytest.mark.parametrize(
    ("setup", "message"),
    [
        ("missing", "no master key"),
        ("permissive", "readable by others"),
        ("short", "not a 256-bit key"),
        ("unknown-current", "no master key"),
    ],
)
def test_master_keys_are_refused_when_missing_unreadable_or_exposed(
    tmp_path: Path, setup: str, message: str
) -> None:
    folder = tmp_path / "master"
    if setup != "missing":
        write_master(folder, "a" * 32, os.urandom(16 if setup == "short" else 32))
    if setup == "permissive":
        (folder / f"{'a' * 32}.key").chmod(0o644)
    if setup == "unknown-current":
        (folder / "current").write_text("b" * 32, encoding="utf-8")
    with pytest.raises(MasterKeyError, match=message):
        MasterKeys.load(folder)


def test_an_unreadable_master_key_is_refused(tmp_path: Path) -> None:
    folder = tmp_path / "master"
    write_master(folder, "a" * 32, os.urandom(32))
    (folder / f"{'a' * 32}.key").chmod(0o000)
    assert not os.access(folder / f"{'a' * 32}.key", os.R_OK), "this test cannot run as root"
    with pytest.raises(MasterKeyError, match="cannot be read"):
        MasterKeys.load(folder)


def test_keys_and_values_never_print_their_material(masters: MasterKeys) -> None:
    key = envelope.DataKey(uuid.UUID(int=1), 1, bytes(range(32)))
    text = f"{key} {key!r} {masters} {masters!r} {masters.current!r}"
    assert bytes(range(32)).hex() not in text
    assert masters.current.material.hex() not in text
    with pytest.raises(TypeError):
        pickle.dumps(key)


def test_the_secret_value_type_yields_a_marker_when_logged_printed_or_serialised() -> None:
    from pydantic import BaseModel, ConfigDict

    secret = SecretValue(PLANTED)
    assert PLANTED not in f"{secret} {secret!r} {[secret]} {json.dumps({'v': secret}, default=str)}"

    class Response(BaseModel):
        model_config = ConfigDict(arbitrary_types_allowed=True)
        value: SecretValue

    assert PLANTED not in Response(value=secret).model_dump_json()
    with pytest.raises(TypeError):
        json.dumps({"v": secret})


def test_secret_values_compare_in_constant_time_and_are_not_hashable() -> None:
    assert SecretValue(PLANTED) == SecretValue(PLANTED)
    assert SecretValue(PLANTED) != SecretValue(PLANTED + "x")
    assert SecretValue(PLANTED) != PLANTED
    with pytest.raises(TypeError):
        hash(SecretValue(PLANTED))


def test_master_keys_are_not_serialised(masters: MasterKeys) -> None:
    with pytest.raises(TypeError):
        pickle.dumps(masters.current)


def test_a_master_key_that_is_not_a_file_is_refused(tmp_path: Path) -> None:
    folder = tmp_path / "master"
    (folder / f"{'a' * 32}.key").mkdir(parents=True)
    (folder / "current").write_text("a" * 32, encoding="utf-8")
    with pytest.raises(MasterKeyError, match="not a file"):
        MasterKeys.load(folder)


async def test_a_data_key_wrapped_by_an_unknown_or_tampered_master_key_fails(
    sealer: Envelope, store: MemoryKeys, tmp_path: Path
) -> None:
    await sealer.encrypt(Scope(WORKSPACE), "value_enc", RECORD, SecretValue(PLANTED))
    (row,) = store.rows.values()
    write_master(tmp_path / "other", "b" * 32, os.urandom(32))
    stranger = MasterKeys.load(tmp_path / "other")
    altered = bytearray(row.blob)
    altered[-1] ^= 1
    header_changed = bytearray(row.blob)
    header_changed[0] ^= 1
    for wrapped, keys in [
        (row, stranger),
        (
            envelope.WrappedKey(
                row.key_id, row.version, row.scope, row.master_key_id, row.blob[:20]
            ),
            sealer.masters,
        ),
        (
            envelope.WrappedKey(
                row.key_id, row.version, row.scope, row.master_key_id, bytes(altered)
            ),
            sealer.masters,
        ),
        (
            envelope.WrappedKey(
                row.key_id, row.version, row.scope, row.master_key_id, bytes(header_changed)
            ),
            sealer.masters,
        ),
        (
            envelope.WrappedKey(
                row.key_id, row.version, Scope(OTHER_WORKSPACE), row.master_key_id, row.blob
            ),
            sealer.masters,
        ),
    ]:
        with pytest.raises(DecryptionError):
            envelope.unwrap(wrapped, keys)


async def test_a_ciphertext_of_an_unknown_format_or_key_fails(sealer: Envelope) -> None:
    blob = await sealer.encrypt(Scope(WORKSPACE), "value_enc", RECORD, SecretValue(PLANTED))
    key = envelope.DataKey(uuid.UUID(int=9), 1, bytes(32))
    with pytest.raises(DecryptionError):
        envelope.open_sealed(blob, key, Scope(WORKSPACE), "value_enc", RECORD)
    unknown = bytes([2]) + blob[1:]
    with pytest.raises(DecryptionError):
        envelope.open_sealed(unknown, key, Scope(WORKSPACE), "value_enc", RECORD)
    other_key = bytearray(blob)
    other_key[5] ^= 1
    with pytest.raises(DecryptionError):
        await sealer.decrypt(Scope(WORKSPACE), "value_enc", RECORD, bytes(other_key))


def test_a_master_key_link_to_nothing_is_refused(tmp_path: Path) -> None:
    folder = tmp_path / "master"
    folder.mkdir()
    (folder / f"{'a' * 32}.key").symlink_to(tmp_path / "gone")
    (folder / "current").write_text("a" * 32, encoding="utf-8")
    with pytest.raises(MasterKeyError, match="cannot be read"):
        MasterKeys.load(folder)


def test_a_secret_is_read_from_json_and_validation_errors_can_hide_it() -> None:
    from pydantic import BaseModel, ConfigDict, ValidationError

    class Request(BaseModel):
        model_config = ConfigDict(hide_input_in_errors=True)
        password: SecretValue

    assert Request.model_validate_json(f'{{"password": "{PLANTED}"}}').password.reveal() == PLANTED
    assert (
        PLANTED not in Request.model_validate_json(f'{{"password": "{PLANTED}"}}').model_dump_json()
    )
    with pytest.raises(ValidationError) as raised:
        Request.model_validate_json('{"password": 88123}')
    assert "88123" not in str(raised.value)
    assert "a secret is text" in str(raised.value)


async def test_the_store_keeps_one_first_key_when_two_are_stored_at_once(
    masters: MasterKeys,
) -> None:
    class RacingKeys(MemoryKeys):
        """Another transaction stores the scope's first key just before this one."""

        async def add(self, wrapped: envelope.WrappedKey) -> None:
            if not self.rows:
                first = envelope.wrap(
                    envelope.DataKey(uuid.UUID(int=7), 1, os.urandom(32)),
                    wrapped.scope,
                    masters.current,
                )
                self.rows[(first.key_id, first.version)] = first
                return
            await super().add(wrapped)

    store = RacingKeys()
    sealer = Envelope(masters, store)
    blob = await sealer.encrypt(Scope(WORKSPACE), "value_enc", RECORD, SecretValue(PLANTED))
    assert envelope.read_header(blob).key_id == uuid.UUID(int=7)
    assert (await sealer.decrypt(Scope(WORKSPACE), "value_enc", RECORD, blob)).reveal() == PLANTED


def test_files_not_named_as_master_keys_are_ignored(tmp_path: Path) -> None:
    folder = tmp_path / "master"
    write_master(folder, "a" * 32, os.urandom(32))
    (folder / "notes.key").write_bytes(b"")
    (folder / ".pending.key.tmp").write_bytes(b"")
    assert set(MasterKeys.load(folder).by_id) == {"a" * 32}
