# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fetch the Node.js of .node-version into TARGET, checked against tools/setup/node.sha256.

Usage: fetch_node.py ROOT TARGET. The build stage of the gateway image runs it to build the web
application (#85, decision 12), with the same version and checksums as `just setup`.
"""

import hashlib
import platform
import sys
import tarfile
import urllib.request
from pathlib import Path

ARCHITECTURES = {"x86_64": "x64", "aarch64": "arm64", "arm64": "arm64"}


def main(argv: list[str]) -> int:
    root, target = Path(argv[1]), Path(argv[2])
    version = (root / ".node-version").read_text(encoding="utf-8").strip()
    architecture = ARCHITECTURES.get(platform.machine())
    if architecture is None:
        print(f"fetch_node: unsupported architecture {platform.machine()}", file=sys.stderr)
        return 1
    archive = f"node-v{version}-linux-{architecture}.tar.xz"
    sums = (root / "tools/setup/node.sha256").read_text(encoding="utf-8").splitlines()
    expected = next((line.split()[0] for line in sums if line.endswith(f"  {archive}")), None)
    if expected is None:
        print(f"fetch_node: no committed checksum for {archive}", file=sys.stderr)
        return 1
    url = f"https://nodejs.org/dist/v{version}/{archive}"
    with urllib.request.urlopen(url, timeout=120) as answer:
        content = answer.read()
    if hashlib.sha256(content).hexdigest() != expected:
        print(f"fetch_node: {archive} does not match its committed checksum", file=sys.stderr)
        return 1
    download = target.with_suffix(".tar.xz")
    download.write_bytes(content)
    target.mkdir(parents=True)
    with tarfile.open(download) as tar:
        for member in tar.getmembers():
            member.name = member.name.split("/", 1)[1] if "/" in member.name else ""
        tar.extractall(target, members=[m for m in tar.getmembers() if m.name], filter="data")
    download.unlink()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
