# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rust crate boundaries of repository.md, "Module boundaries", "Rust" rules 1 and 3.

Usage: rust_boundaries.py [ROOT]. Reads ROOT/crates/*/Cargo.toml and the WebAssembly binding's
ROOT/packages/core-wasm/crate/Cargo.toml (#155), and prints one line per
forbidden dependency between DataLab crates and per crate that leaves the workspace lints, which
forbid unsafe code.
"""

import sys
import tomllib
from pathlib import Path
from typing import Any

ALLOWED_DATALAB_DEPENDENCIES = {
    "dl-expr": set(),
    "dl-sheet": {"dl-expr"},
    "dl-doc": {"dl-expr"},
    "dl-sync": {"dl-doc"},
    "dl-py": {"dl-expr", "dl-sheet", "dl-doc"},
    "dl-wasm": {"dl-expr", "dl-sheet", "dl-doc"},
}
# The binding layers require unsafe (wasm-bindgen generates it); they declare their own lints
# (rule 3).
OWN_LINTS = {"dl-py", "dl-wasm"}
MANIFESTS = ("crates/*/Cargo.toml", "packages/core-wasm/crate/Cargo.toml")
DEPENDENCY_TABLES = ("dependencies", "dev-dependencies", "build-dependencies")


def dependency_names(manifest: dict[str, Any]) -> set[str]:
    tables = [manifest, *manifest.get("target", {}).values()]
    return {name for table in tables for key in DEPENDENCY_TABLES for name in table.get(key, {})}


def check_crate(manifest_path: Path) -> list[str]:
    manifest = tomllib.loads(manifest_path.read_text(encoding="utf-8"))
    crate = manifest["package"]["name"]
    allowed = ALLOWED_DATALAB_DEPENDENCIES.get(crate)
    if allowed is None:
        return [f"{manifest_path}: crate {crate} has no entry in the boundary table of this check"]
    problems = [
        f"{manifest_path}: {crate} cannot depend on {name} (rule 1)"
        for name in sorted(dependency_names(manifest))
        if name in ALLOWED_DATALAB_DEPENDENCIES and name not in allowed
    ]
    if crate not in OWN_LINTS and manifest.get("lints", {}).get("workspace") is not True:
        problems.append(f"{manifest_path}: {crate} must use the workspace lints (rule 3)")
    return problems


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path()
    manifests = sorted(m for pattern in MANIFESTS for m in root.glob(pattern))
    problems = [p for m in manifests for p in check_crate(m)]
    for problem in problems:
        print(problem)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
