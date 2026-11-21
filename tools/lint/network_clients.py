# SPDX-License-Identifier: AGPL-3.0-or-later
"""Network clients only behind the outgoing-connection guard (NFR-SEC-022, T-SRC-02; WP-M1-14,
acceptance criterion 6; #70, decision 10).

Usage: network_clients.py [ROOT]. Scans the Python files under ROOT/services, tests excepted. A
module that imports a network client (`import httpx`, `from socket import ...`,
`importlib.import_module("requests")`) is reported, unless it is the guard itself,
`datalab_common/egress.py`, or it carries the line

    # datalab: internal-network — <reason>

which declares that it connects only to DataLab's own services or to a destination the operator
set in datalab.env, never to one a user supplied. The reason is required; the line is reviewed
like any other code.
"""

import ast
import re
import sys
from collections.abc import Iterator
from pathlib import Path

CLIENTS = frozenset(
    {
        "socket",
        "http.client",
        "urllib.request",
        "urllib3",
        "httpx",
        "httpcore",
        "requests",
        "aiohttp",
        "asyncpg",
        "psycopg",
        "psycopg2",
        "smtplib",
        "aiosmtplib",
        "ftplib",
        "telnetlib",
        "valkey",
        "redis",
    }
)
GUARD = "services/common/datalab_common/egress.py"
MARKER = re.compile(r"^#[ \t]*datalab:[ \t]*internal-network[ \t]*[—-]+[ \t]*\S", re.MULTILINE)
MESSAGE = (
    "network client outside the outgoing-connection guard: use datalab_common.egress, or declare "
    "'# datalab: internal-network — <reason>' for DataLab's own services"
)


def _client(name: str) -> bool:
    return any(name == client or name.startswith(client + ".") for client in CLIENTS)


def imports(tree: ast.AST) -> Iterator[int]:
    """The lines importing a network client."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(_client(alias.name) for alias in node.names):
                yield node.lineno
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module is not None:
            parent = node.module
            if _client(parent) or any(_client(f"{parent}.{alias.name}") for alias in node.names):
                yield node.lineno
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute | ast.Name)
            and (node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id)
            in {"import_module", "__import__"}
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
            and _client(node.args[0].value)
        ):
            yield node.lineno


def problems(source: str, name: str) -> list[int]:
    if name == GUARD or MARKER.search(source) is not None:
        return []
    return sorted(set(imports(ast.parse(source, filename=name))))


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path()
    found = 0
    for path in sorted((root / "services").rglob("*.py")):
        name = path.relative_to(root).as_posix()
        if "/tests/" in name:
            continue
        for line in problems(path.read_text(encoding="utf-8"), name):
            print(f"{name}:{line}: {MESSAGE}")
            found += 1
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
