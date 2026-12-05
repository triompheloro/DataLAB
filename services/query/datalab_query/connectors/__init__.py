# SPDX-License-Identifier: AGPL-3.0-or-later
"""The connectors part of the query service (query-engine.md, "Connectors"; see README.md)."""

import logging
from typing import Final

from datalab_query.connectors.protocol import (
    Capabilities,
    Column,
    Connector,
    ConnectorError,
    Credentials,
    Description,
    Settings,
    Table,
    TableRef,
    Target,
    TestResult,
    Tls,
)
from datalab_query.connectors.registry import Registry, discover

# The drivers log what they are told, which includes the user a failed login names and the server's
# own answers: none of it is to reach a log (FR-PREP-006; conventions.md, "Logging").
DRIVER_LOGGERS: Final = ("pg8000", "pymysql", "pytds")
for _name in DRIVER_LOGGERS:
    logging.getLogger(_name).setLevel(logging.CRITICAL + 1)

__all__ = [
    "Capabilities",
    "Column",
    "Connector",
    "ConnectorError",
    "Credentials",
    "Description",
    "Registry",
    "Settings",
    "Table",
    "TableRef",
    "Target",
    "TestResult",
    "Tls",
    "discover",
]
