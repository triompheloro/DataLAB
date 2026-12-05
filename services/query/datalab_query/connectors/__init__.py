# SPDX-License-Identifier: AGPL-3.0-or-later
"""The connectors part of the query service (query-engine.md, "Connectors"; see README.md)."""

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
