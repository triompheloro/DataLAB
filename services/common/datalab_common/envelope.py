# SPDX-License-Identifier: AGPL-3.0-or-later
"""The secrets envelope (NFR-SEC-002; secrets-and-crypto.md, "Algorithms", "Key hierarchy").

- The master key: 256 bits in a file of the secrets volume, `keys/master/<id>.key`, the current
  one named in `keys/master/current`. Earlier keys stay beside it during a rotation. Services
  load them each time they need them (`MasterKeys.load`), so a rotation needs no restart.
- Data keys: one per scope (the platform, or a workspace), random, stored in the database only
  wrapped by the master key with AES-256-GCM.
- Values: AES-256-GCM under the scope's data key, with a random 96-bit nonce and associated data
  binding the ciphertext to its scope, its record and its field: moved anywhere else, it does
  not decrypt.

Envelope of a value, all integers big-endian:

    format version (1) | algorithm (1) | data key id (16) | data key version (4) | nonce (12)
    | ciphertext and tag

The header is part of the associated data. A wrapped data key has the same layout, with the
master key's id in place of the data key's and version 0. Every failure to decrypt raises the
same `DecryptionError`, which says nothing about the content.

Only the `cryptography` library's primitives are used; nothing here is a primitive.
"""

import os
import re
import stat
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final, Protocol

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from datalab_common.config import SecretValue

FORMAT_VERSION: Final = 1
AES_256_GCM: Final = 1
KEY_BYTES: Final = 32
NONCE_BYTES: Final = 12
HEADER_BYTES: Final = 1 + 1 + 16 + 4 + NONCE_BYTES
CURRENT_FILE: Final = "current"
MASTER_KEY_ID = re.compile(r"[0-9a-f]{32}")
# Where the master keys are, under a service's secrets path.
MASTER_FOLDER: Final = "keys/master"
VALUE_LABEL: Final = b"datalab secret value\x00"
KEY_LABEL: Final = b"datalab data key\x00"


class DecryptionError(Exception):
    """A ciphertext did not decrypt. The message is the same whatever the reason."""

    def __init__(self) -> None:
        super().__init__("the secret cannot be decrypted")


class MasterKeyError(Exception):
    """The master key files cannot be used; the service refuses to start (T-STO-06)."""


@dataclass(frozen=True)
class Scope:
    """Where a secret belongs: a workspace, or the platform when `workspace_id` is None."""

    workspace_id: uuid.UUID | None

    def encoded(self) -> bytes:
        return b"\x00" * 17 if self.workspace_id is None else b"\x01" + self.workspace_id.bytes


@dataclass(frozen=True, slots=True)
class MasterKey:
    id: str
    material: bytes = field(repr=False)

    def __reduce__(self) -> tuple[object, ...]:
        raise TypeError("a key is not serialised")


@dataclass(frozen=True, slots=True)
class DataKey:
    key_id: uuid.UUID
    version: int
    material: bytes = field(repr=False)

    def __reduce__(self) -> tuple[object, ...]:
        raise TypeError("a key is not serialised")


@dataclass(frozen=True, slots=True)
class WrappedKey:
    """A data key as the database stores it."""

    key_id: uuid.UUID
    version: int
    scope: Scope
    master_key_id: str
    blob: bytes


@dataclass(frozen=True, slots=True)
class Header:
    format_version: int
    algorithm: int
    key_id: uuid.UUID
    key_version: int
    nonce: bytes


class MasterKeys:
    """The master keys on the secrets volume: the current one, and earlier ones kept during a
    rotation to unwrap the data keys not yet re-wrapped."""

    def __init__(self, current: MasterKey, by_id: dict[str, MasterKey]) -> None:
        self.current = current
        self.by_id = by_id

    def __repr__(self) -> str:
        return f"MasterKeys(current={self.current.id!r}, known={sorted(self.by_id)!r})"

    @classmethod
    def load(cls, folder: Path) -> MasterKeys:
        try:
            current_id = (folder / CURRENT_FILE).read_text(encoding="utf-8").strip()
        except OSError:
            raise MasterKeyError(f"no master key in {folder}") from None
        by_id = {}
        for path in sorted(folder.glob("*.key")):
            # Only keys named as install and rotation name them; anything else is not a key.
            if MASTER_KEY_ID.fullmatch(path.stem):
                by_id[path.stem] = MasterKey(path.stem, _read_key(path))
        if current_id not in by_id:
            raise MasterKeyError(f"no master key {current_id!r} in {folder}")
        return cls(by_id[current_id], by_id)


def _read_key(path: Path) -> bytes:
    try:
        status = path.stat()
    except OSError:
        raise MasterKeyError(f"master key {path.name} cannot be read") from None
    if not stat.S_ISREG(status.st_mode):
        raise MasterKeyError(f"master key {path.name} is not a file")
    if status.st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise MasterKeyError(f"master key {path.name} is readable by others than its owner")
    try:
        material = path.read_bytes()
    except OSError:
        raise MasterKeyError(f"master key {path.name} cannot be read") from None
    if len(material) != KEY_BYTES:
        raise MasterKeyError(f"master key {path.name} is not a 256-bit key")
    return material


def _header(key_id: bytes, version: int, nonce: bytes) -> bytes:
    return bytes([FORMAT_VERSION, AES_256_GCM]) + key_id + version.to_bytes(4, "big") + nonce


def read_header(blob: bytes) -> Header:
    if len(blob) < HEADER_BYTES + 16:
        raise DecryptionError
    return Header(
        format_version=blob[0],
        algorithm=blob[1],
        key_id=uuid.UUID(bytes=blob[2:18]),
        key_version=int.from_bytes(blob[18:22], "big"),
        nonce=blob[22:HEADER_BYTES],
    )


def associated_data(header: bytes, scope: Scope, field_name: str, record_id: uuid.UUID) -> bytes:
    """What a value's ciphertext is bound to: its header, scope, field and record."""
    name = field_name.encode("utf-8")
    return (
        VALUE_LABEL
        + header
        + scope.encoded()
        + len(name).to_bytes(2, "big")
        + name
        + record_id.bytes
    )


def seal(
    value: SecretValue,
    key: DataKey,
    scope: Scope,
    field_name: str,
    record_id: uuid.UUID,
    *,
    nonce: bytes | None = None,
) -> bytes:
    """Encrypt `value` under `key`. `nonce` is for known-answer tests only; it is random
    otherwise, and a nonce is never reused with a key by chance (2^-32 after 2^32 values)."""
    used = nonce if nonce is not None else os.urandom(NONCE_BYTES)
    header = _header(key.key_id.bytes, key.version, used)
    aad = associated_data(header, scope, field_name, record_id)
    return header + AESGCM(key.material).encrypt(used, value.reveal().encode("utf-8"), aad)


def open_sealed(
    blob: bytes, key: DataKey, scope: Scope, field_name: str, record_id: uuid.UUID
) -> SecretValue:
    header = read_header(blob)
    if (header.format_version, header.algorithm) != (FORMAT_VERSION, AES_256_GCM):
        raise DecryptionError
    if (header.key_id, header.key_version) != (key.key_id, key.version):
        raise DecryptionError
    aad = associated_data(blob[:HEADER_BYTES], scope, field_name, record_id)
    try:
        plain = AESGCM(key.material).decrypt(header.nonce, blob[HEADER_BYTES:], aad)
        return SecretValue(plain.decode("utf-8"))
    except InvalidTag, UnicodeDecodeError, ValueError:
        raise DecryptionError from None


def _key_aad(header: bytes, key_id: uuid.UUID, version: int, scope: Scope) -> bytes:
    return KEY_LABEL + header + key_id.bytes + version.to_bytes(4, "big") + scope.encoded()


def wrap(key: DataKey, scope: Scope, master: MasterKey) -> WrappedKey:
    nonce = os.urandom(NONCE_BYTES)
    header = _header(bytes.fromhex(master.id), 0, nonce)
    aad = _key_aad(header, key.key_id, key.version, scope)
    blob = header + AESGCM(master.material).encrypt(nonce, key.material, aad)
    return WrappedKey(key.key_id, key.version, scope, master.id, blob)


def unwrap(wrapped: WrappedKey, masters: MasterKeys) -> DataKey:
    master = masters.by_id.get(wrapped.master_key_id)
    if master is None or len(wrapped.blob) < HEADER_BYTES + 16:
        raise DecryptionError
    header = wrapped.blob[:HEADER_BYTES]
    if header[:2] != bytes([FORMAT_VERSION, AES_256_GCM]) or header[2:18] != bytes.fromhex(
        master.id
    ):
        raise DecryptionError
    aad = _key_aad(header, wrapped.key_id, wrapped.version, wrapped.scope)
    try:
        material = AESGCM(master.material).decrypt(header[22:], wrapped.blob[HEADER_BYTES:], aad)
    except InvalidTag:
        raise DecryptionError from None
    return DataKey(wrapped.key_id, wrapped.version, material)


def rewrap(wrapped: WrappedKey, masters: MasterKeys) -> WrappedKey:
    """The same data key wrapped by the current master key (unchanged if it already is)."""
    if wrapped.master_key_id == masters.current.id:
        return wrapped
    return wrap(unwrap(wrapped, masters), wrapped.scope, masters.current)


class KeyStore(Protocol):
    """Where wrapped data keys are kept (the database, in the services)."""

    async def current(self, scope: Scope) -> WrappedKey | None: ...
    async def find(self, key_id: uuid.UUID, version: int) -> WrappedKey | None: ...
    async def add(self, wrapped: WrappedKey) -> None:
        """Store a new data key; keep the existing one if the scope's version is taken."""
        ...


class Envelope:
    """Encrypt and decrypt secrets for a scope, without the caller handling any key."""

    def __init__(self, masters: MasterKeys, keys: KeyStore) -> None:
        self.masters = masters
        self.keys = keys

    async def _current_key(self, scope: Scope) -> DataKey:
        wrapped = await self.keys.current(scope)
        if wrapped is None:
            key = DataKey(uuid.uuid7(), 1, os.urandom(KEY_BYTES))
            await self.keys.add(wrap(key, scope, self.masters.current))
            # Another transaction may have stored the scope's first key at the same time; the
            # store keeps one, and that is the one to use.
            wrapped = await self.keys.current(scope)
            if wrapped is None:
                raise DecryptionError
        return unwrap(wrapped, self.masters)

    async def encrypt(
        self, scope: Scope, field_name: str, record_id: uuid.UUID, value: SecretValue
    ) -> bytes:
        return seal(value, await self._current_key(scope), scope, field_name, record_id)

    async def decrypt(
        self, scope: Scope, field_name: str, record_id: uuid.UUID, blob: bytes
    ) -> SecretValue:
        header = read_header(blob)
        wrapped = await self.keys.find(header.key_id, header.key_version)
        if wrapped is None or wrapped.scope != scope:
            raise DecryptionError
        return open_sealed(blob, unwrap(wrapped, self.masters), scope, field_name, record_id)
