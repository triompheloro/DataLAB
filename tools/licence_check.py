# SPDX-License-Identifier: AGPL-3.0-or-later
"""Licence check of every dependency against the allow-list (NFR-MNT-001, ADR-0018).

Usage: licence_check.py [--packages FILE]. Without an option, reads the dependencies of the three
lock files: Python from uv.lock with the metadata of the synchronised environment, JavaScript
through `pnpm licenses list`, Rust through `cargo metadata`. With --packages, checks the packages
of a JSON file instead (a list of {ecosystem, name, version, licence}), which the tests use.

A licence that cannot be determined is refused unless tools/licence-records.toml records it.
"""

import json
import re
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOW_LIST = ROOT / "tools" / "licence-allow-list.txt"
RECORDS = ROOT / "tools" / "licence-records.toml"
UNKNOWN = "unknown"
# Trove classifiers that name exactly one SPDX licence. "BSD License" is ambiguous and absent.
CLASSIFIERS = {
    "License :: OSI Approved :: MIT License": "MIT",
    "License :: OSI Approved :: Apache Software License": "Apache-2.0",
    "License :: OSI Approved :: Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0",
    "License :: OSI Approved :: ISC License (ISCL)": "ISC",
    "License :: OSI Approved :: Python Software Foundation License": "PSF-2.0",
}
TOKEN = re.compile(r"\(|\)|[A-Za-z0-9.+-]+")


@dataclass(frozen=True)
class Package:
    ecosystem: str
    name: str
    version: str
    licence: str


class ExpressionError(ValueError):
    """The licence text is not an SPDX expression."""


def allowed_licences() -> set[str]:
    lines = ALLOW_LIST.read_text(encoding="utf-8").splitlines()
    return {line.strip() for line in lines if line.strip() and not line.startswith("#")}


class _Expression:
    """Recursive-descent evaluation of an SPDX expression against the allow-list."""

    def __init__(self, expression: str, allowed: set[str]) -> None:
        self.text = expression
        self.words = TOKEN.findall(expression.removesuffix("+"))
        if not self.words or "".join(self.words) != re.sub(r"\s", "", expression):
            raise ExpressionError(expression)
        self.allowed = allowed
        self.position = 0

    def peek(self) -> str:
        return self.words[self.position] if self.position < len(self.words) else ""

    def take(self) -> str:
        word = self.peek()
        if not word:
            raise ExpressionError(self.text)
        self.position += 1
        return word

    def evaluate(self) -> bool:
        result = self.either()
        if self.position != len(self.words):
            raise ExpressionError(self.text)
        return result

    def either(self) -> bool:
        result = self.both()
        while self.peek().upper() == "OR":
            self.take()
            result = self.both() or result
        return result

    def both(self) -> bool:
        result = self.term()
        while self.peek().upper() == "AND":
            self.take()
            result = self.term() and result
        return result

    def term(self) -> bool:
        word = self.take()
        if word == "(":
            result = self.either()
            if self.take() != ")":
                raise ExpressionError(self.text)
            return result
        if word in {")", "AND", "OR", "WITH"}:
            raise ExpressionError(self.text)
        if self.peek() == "WITH":
            # A licence exception only adds permissions to its base licence.
            self.take()
            self.take()
        return word in self.allowed


def is_allowed(expression: str, allowed: set[str]) -> bool:
    """Evaluate an SPDX expression: OR needs one allowed side, AND needs both."""
    return _Expression(expression, allowed).evaluate()


def recorded() -> dict[tuple[str, str, str], str]:
    records = tomllib.loads(RECORDS.read_text(encoding="utf-8")).get("record", [])
    return {(r["ecosystem"], r["name"], r["version"]): r["licence"] for r in records}


def python_licence(name: str, version: str) -> str:
    try:
        distribution = metadata.distribution(name)
    except metadata.PackageNotFoundError:
        return UNKNOWN
    if distribution.version != version:
        return UNKNOWN
    fields = distribution.metadata
    expression = fields.get("License-Expression")
    if expression:
        return str(expression)
    licences = [c for c in fields.get_all("Classifier") or [] if c.startswith("License ::")]
    if licences:
        # Every licence classifier must be understood; one unknown makes the licence unknown.
        mapped = {CLASSIFIERS.get(c, UNKNOWN) for c in licences}
        return mapped.pop() if len(mapped) == 1 else UNKNOWN
    return str(fields.get("License") or UNKNOWN)


def python_packages() -> list[Package]:
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    return [
        Package("python", p["name"], p["version"], python_licence(p["name"], p["version"]))
        for p in lock["package"]
        if "registry" in p.get("source", {})
    ]


def javascript_packages() -> list[Package]:
    listing = subprocess.run(
        ["pnpm", "licenses", "list", "--json", "--recursive"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return [
        Package("npm", entry["name"], version, UNKNOWN if licence == "Unknown" else licence)
        for licence, entries in json.loads(listing).items()
        for entry in entries
        for version in entry["versions"]
    ]


def rust_packages() -> list[Package]:
    listing = subprocess.run(
        ["cargo", "metadata", "--format-version", "1", "--locked", "--offline"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return [
        Package("rust", p["name"], p["version"], p.get("license") or UNKNOWN)
        for p in json.loads(listing)["packages"]
        if p.get("source") is not None
    ]


def problems(packages: list[Package]) -> list[str]:
    allowed = allowed_licences()
    records = recorded()
    found = []
    for package in sorted(set(packages), key=lambda p: (p.ecosystem, p.name, p.version)):
        key = (package.ecosystem, package.name, package.version)
        licence = records.get(key, package.licence)
        label = f"{package.ecosystem} {package.name} {package.version}"
        if licence == UNKNOWN:
            found.append(f"{label}: licence unknown; record it in tools/licence-records.toml")
            continue
        try:
            if not is_allowed(licence, allowed):
                found.append(f"{label}: licence '{licence}' is not on the allow-list")
        except ExpressionError:
            found.append(f"{label}: licence '{licence}' is not an SPDX expression; record it")
    return found


def load_packages(argv: list[str]) -> list[Package]:
    if len(argv) == 3 and argv[1] == "--packages":
        entries = json.loads(Path(argv[2]).read_text(encoding="utf-8"))
        return [Package(**entry) for entry in entries]
    return [*python_packages(), *javascript_packages(), *rust_packages()]


def main(argv: list[str]) -> int:
    packages = load_packages(argv)
    found = problems(packages)
    for problem in found:
        print(problem)
    if not found:
        print(f"{len(set(packages))} dependencies, all on the licence allow-list")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
