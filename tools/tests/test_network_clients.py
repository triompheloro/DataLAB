# SPDX-License-Identifier: AGPL-3.0-or-later
"""The network-client lint (WP-M1-14, acceptance criterion 6; NFR-SEC-022, T-SRC-02)."""

import network_clients
import pytest

pytestmark = [pytest.mark.req("NFR-SEC-022"), pytest.mark.req("T-SRC-02")]
NAME = "services/api/datalab_api/connections/fetch.py"


@pytest.mark.parametrize(
    "source",
    [
        "import httpx",
        "import requests",
        "import socket",
        "import urllib.request",
        "from urllib import request",
        "from http import client",
        "import http.client as h",
        "from aiohttp import ClientSession",
        "import asyncpg",
        "from psycopg import connect",
        "import smtplib",
        "from valkey.asyncio import Valkey",
        "import importlib\nimportlib.import_module('httpx')",
        "__import__('socket')",
        "def f():\n    import httpx",
    ],
)
def test_a_network_client_outside_the_guard_fails(source: str) -> None:
    assert network_clients.problems(source, NAME) != []


@pytest.mark.parametrize(
    "source",
    [
        "import json",
        "from urllib.parse import urlsplit",
        "import ssl",
        "from datalab_common import egress",
        "import httpxx",
        "from . import socket",
    ],
)
def test_other_imports_pass(source: str) -> None:
    assert network_clients.problems(source, NAME) == []


def test_the_guard_and_declared_internal_modules_pass() -> None:
    assert network_clients.problems("import httpx", network_clients.GUARD) == []
    declared = "# datalab: internal-network — calls between DataLab services\nimport httpx"
    assert network_clients.problems(declared, NAME) == []
    # A declaration without its reason does not count.
    assert network_clients.problems("# datalab: internal-network —\nimport httpx", NAME) == [2]
