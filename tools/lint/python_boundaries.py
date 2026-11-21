# SPDX-License-Identifier: AGPL-3.0-or-later
"""Backend module boundaries of repository.md, "Module boundaries", "Backend" rules 1, 2 and 5.

Usage: python_boundaries.py [ROOT]. Scans the Python files under ROOT/services and
ROOT/packages and prints one line per forbidden import.
"""

import ast
import sys
from collections.abc import Iterator
from pathlib import Path

API = "datalab_api"
# Rule 2: common <- auth, authz, audit <- catalogue <- prepare <- semantic <- documents,
# notebooks, ml <- jobs, admin, sandbox_api, events. A module may import modules of its own rank
# or a lower one. db/ (table definitions, rule 3) may be imported by all and imports no module.
API_RANK = {
    "auth": 1,
    "authz": 1,
    "audit": 1,
    "catalogue": 2,
    "prepare": 3,
    "semantic": 4,
    "documents": 5,
    "notebooks": 5,
    "ml": 5,
    "jobs": 6,
    "admin": 6,
    "sandbox_api": 6,
    "events": 6,
}
# Rule 1: a module's public surface. db/ is the shared table definitions (rule 3).
PUBLIC_SURFACE = {"service", "schemas"}
API_MODULES = set(API_RANK)
# Rule 5: third-party modules reserved to one service.
RESERVED = {
    "duckdb": "services/query",
    "docker": "services/launcher",
    "podman": "services/launcher",
    # Queries go through SQLAlchemy, where the SQL lint can see them; only datalab_common's
    # database access may use the driver directly.
    "asyncpg": "services/common",
}
SERVICE_PACKAGES = {"datalab_api", "datalab_query", "datalab_worker", "datalab_launcher"}


def module_name(path: Path, root: Path) -> tuple[str, str]:
    """Return the dotted module name of a file and its project directory, e.g. services/api."""
    relative = path.relative_to(root).parts
    project = "/".join(relative[:2])
    dotted = list(relative[2:])
    dotted[-1] = dotted[-1].removesuffix(".py")
    if dotted[-1] == "__init__":
        dotted.pop()
    return ".".join(dotted), project


def imported(tree: ast.Module, module: str, is_package: bool) -> Iterator[tuple[int, str]]:
    """Yield (line, dotted target) for every import, with names of `from` imports appended."""
    package = module if is_package else module.rpartition(".")[0]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                anchor = package.split(".")[: len(package.split(".")) - node.level + 1]
                base = ".".join([*anchor, base] if base else anchor)
            for alias in node.names:
                yield node.lineno, f"{base}.{alias.name}"


def violation(module: str, project: str, target: str) -> str | None:
    parts = target.split(".")
    own = module.split(".")
    reserved_to = RESERVED.get(parts[0])
    if reserved_to is not None and project != reserved_to:
        return f"only {reserved_to} imports {parts[0]} (rule 5)"
    if own[0] == "datalab_common" and parts[0] in SERVICE_PACKAGES:
        return f"datalab_common is below every service and cannot import {parts[0]} (rule 2)"
    if own[0] != API or len(own) < 2 or parts[0] != API or len(parts) < 2:
        return None
    source, dest = own[1], parts[1]
    if source == "db" and dest in API_MODULES:
        return f"db defines tables and imports no module of the API service, not {dest} (rule 2)"
    if dest == source or dest not in API_MODULES:
        return None
    if len(parts) < 3 or parts[2] not in PUBLIC_SURFACE:
        return f"import only {API}.{dest}.service or .schemas, not {target} (rule 1)"
    if source in API_RANK and dest in API_RANK and API_RANK[dest] > API_RANK[source]:
        return f"{source} cannot depend on {dest}, later in the dependency order (rule 2)"
    return None


def check(root: Path) -> list[str]:
    problems = []
    files = [p for top in ("services", "packages") for p in sorted((root / top).rglob("*.py"))]
    for path in files:
        module, project = module_name(path, root)
        if not module or module.split(".")[0] == "tests":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for line, target in imported(tree, module, path.name == "__init__.py"):
            reason = violation(module, project, target)
            if reason is not None:
                problems.append(f"{path}:{line}: module boundary: {reason}")
    return problems


def main(argv: list[str]) -> int:
    problems = check(Path(argv[1]) if len(argv) > 1 else Path())
    for problem in problems:
        print(problem)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
