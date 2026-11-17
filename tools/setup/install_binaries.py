# SPDX-License-Identifier: AGPL-3.0-or-later
"""Install the pinned command-line tools of binaries.toml into .toolchains/bin.

Usage: install_binaries.py [NAME ...]. Without names, installs every tool. A download whose
SHA-256 differs from the committed value is refused. Runs on the system Python (3.11 or later) so
that continuous integration can install uv and just before anything else.
"""

import hashlib
import io
import platform
import sys
import tarfile
import tomllib
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TARGET = ROOT / ".toolchains" / "bin"
ARCH_NAMES = {
    "x86_64": {"arch": "x86_64", "goarch": "amd64", "gitleaks_arch": "x64"},
    "aarch64": {"arch": "aarch64", "goarch": "arm64", "gitleaks_arch": "arm64"},
}
VERSION_FILE = ".version-{name}"


def machine() -> str:
    name = platform.machine().lower()
    return {"amd64": "x86_64", "arm64": "aarch64"}.get(name, name)


def install(name: str, spec: dict[str, object], arch: str) -> None:
    version = str(spec["version"])
    marker = TARGET / VERSION_FILE.format(name=name)
    if marker.is_file() and marker.read_text(encoding="utf-8") == version:
        return
    names = {**ARCH_NAMES[arch], "version": version}
    url = str(spec["url"]).format(**names)
    if not url.startswith("https://"):
        raise SystemExit(f"install_binaries: {name}: only https downloads are allowed")
    expected = spec["sha256"]
    if not isinstance(expected, dict):
        raise SystemExit(f"install_binaries: {name}: sha256 must be a table per architecture")
    with urllib.request.urlopen(url, timeout=120) as response:  # noqa: S310 (https checked above)
        payload = response.read()
    digest = hashlib.sha256(payload).hexdigest()
    if digest != expected[arch]:
        raise SystemExit(f"install_binaries: {name}: checksum mismatch for {url}")
    TARGET.mkdir(parents=True, exist_ok=True)
    executable = TARGET / name
    member = spec.get("member")
    if member is None:
        executable.write_bytes(payload)
    else:
        with tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz") as archive:
            extracted = archive.extractfile(str(member).format(**names))
            if extracted is None:
                raise SystemExit(f"install_binaries: {name}: {member} not found in the archive")
            executable.write_bytes(extracted.read())
    executable.chmod(0o755)
    marker.write_text(version, encoding="utf-8")
    print(f"installed {name} {version}")


def main(argv: list[str]) -> int:
    tools = tomllib.loads((ROOT / "tools/setup/binaries.toml").read_text(encoding="utf-8"))
    arch = machine()
    if arch not in ARCH_NAMES:
        raise SystemExit(f"install_binaries: unsupported architecture {arch}")
    for name in argv[1:] or list(tools):
        install(name, tools[name], arch)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
