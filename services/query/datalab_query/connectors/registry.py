# SPDX-License-Identifier: AGPL-3.0-or-later
"""Finding the connectors (NFR-MNT-007): one directory each, none named by the core."""

import importlib
import pkgutil
from dataclasses import dataclass, field
from types import ModuleType
from typing import Final

from datalab_query.connectors.protocol import Connector

ATTRIBUTE: Final = "CONNECTOR"


class DuplicateConnectorError(Exception):
    """Two directories claim one `type_id`."""


@dataclass
class Registry:
    connectors: dict[str, Connector] = field(default_factory=dict)

    def add(self, connector: Connector) -> None:
        if connector.type_id in self.connectors:
            raise DuplicateConnectorError(connector.type_id)
        self.connectors[connector.type_id] = connector

    def get(self, type_id: str) -> Connector | None:
        return self.connectors.get(type_id)

    def listed(self) -> list[Connector]:
        return [self.connectors[name] for name in sorted(self.connectors)]


def discover(package: ModuleType | str = "datalab_query.connectors") -> Registry:
    """Every subpackage of `package` that defines `CONNECTOR`. A directory without it (the file
    connectors read Parquet, not a source) is not a connector and is passed over."""
    module = importlib.import_module(package) if isinstance(package, str) else package
    found = Registry()
    for info in pkgutil.iter_modules(module.__path__):
        if not info.ispkg:
            continue
        inner = importlib.import_module(f"{module.__name__}.{info.name}")
        connector = getattr(inner, ATTRIBUTE, None)
        if connector is not None:
            found.add(connector)
    return found
