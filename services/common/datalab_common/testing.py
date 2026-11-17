# SPDX-License-Identifier: AGPL-3.0-or-later
"""Helpers for the tests of every service: a controlled clock and captured JSON log lines."""

import io
import json
import logging
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import pytest

from datalab_common import logs
from datalab_common.clock import Clock, ManualClock


class CapturedLogs:
    def __init__(self, stream: io.StringIO) -> None:
        self.stream = stream

    def raw(self) -> list[str]:
        return self.stream.getvalue().splitlines()

    def lines(self) -> list[dict[str, object]]:
        return [json.loads(line) for line in self.raw()]


@contextmanager
def capture_logs(service: str, level: str, clock: Clock | None = None) -> Iterator[CapturedLogs]:
    """Configure logging as a service does, into memory, and restore it afterwards."""
    stream = io.StringIO()
    root = logging.getLogger()
    saved = (list(root.handlers), root.level)
    try:
        logs.configure(service, level, clock=clock, stream=stream)
        yield CapturedLogs(stream)
    finally:
        root.handlers[:] = saved[0]
        root.setLevel(saved[1])


# Pytest fixtures, available to the tests of every service: the root conftest.py loads this
# module as a plugin.

START = datetime(2026, 11, 17, 9, 30, tzinfo=UTC)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def clock() -> ManualClock:
    """A clock at a fixed time, moved only by the test."""
    return ManualClock(START)


@pytest.fixture
def captured(clock: ManualClock) -> Iterator[CapturedLogs]:
    """The service's log lines, written at level debug with `clock`."""
    with capture_logs("test", "debug", clock) as captured:
        yield captured


def issue_certificates(folder: Path, names: list[str]) -> Path:
    """A private authority in `folder`, and for each name a secrets folder holding `tls/` with
    the authority's root and a certificate for that name, valid as server and client. Returns
    the authority's root. Uses the `openssl` command, as the installer does."""
    folder.mkdir(parents=True, exist_ok=True)
    root, root_key = folder / "ca.pem", folder / "ca.key"
    _openssl(
        "req",
        "-x509",
        "-newkey",
        "ec",
        "-pkeyopt",
        "ec_paramgen_curve:P-256",
        "-nodes",
        "-keyout",
        root_key,
        "-out",
        root,
        "-days",
        "2",
        "-subj",
        "/CN=Test authority",
        "-addext",
        "basicConstraints=critical,CA:TRUE",
        "-addext",
        "keyUsage=critical,keyCertSign,cRLSign",
    )
    for name in names:
        target = folder / name / "tls"
        target.mkdir(parents=True, exist_ok=True)
        key, request, extensions = target / "key.pem", target / "request.csr", target / "ext.cnf"
        extensions.write_text(
            f"subjectAltName=DNS:{name}\nextendedKeyUsage=serverAuth,clientAuth\n"
            "basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n",
            encoding="utf-8",
        )
        _openssl(
            "req",
            "-newkey",
            "ec",
            "-pkeyopt",
            "ec_paramgen_curve:P-256",
            "-nodes",
            "-keyout",
            key,
            "-out",
            request,
            "-subj",
            f"/CN={name}",
        )
        _openssl(
            "x509",
            "-req",
            "-in",
            request,
            "-CA",
            root,
            "-CAkey",
            root_key,
            "-CAcreateserial",
            "-out",
            target / "cert.pem",
            "-days",
            "2",
            "-extfile",
            extensions,
        )
        (target / "ca.pem").write_bytes(root.read_bytes())
    return root


def _openssl(*arguments: str | Path) -> None:
    # The system's openssl command with fixed arguments.
    subprocess.run(["openssl", *map(str, arguments)], check=True, capture_output=True)  # noqa: S603, S607


def write_master_key(secrets: Path) -> None:
    """The API's keys as install writes them: the master key (keys/master/<id>.key and
    `current`) and the audit checkpoint key, readable by their owner only."""
    folder = secrets / "keys" / "master"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{'a' * 32}.key").write_bytes(bytes(32))
    (folder / f"{'a' * 32}.key").chmod(0o400)
    (folder / "current").write_text("a" * 32, encoding="utf-8")
    audit_key = secrets / "keys" / "audit_checkpoint.key"
    audit_key.write_bytes(bytes(range(32)))
    audit_key.chmod(0o400)
