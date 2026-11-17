# SPDX-License-Identifier: AGPL-3.0-or-later
"""Known-vulnerability check of the dependencies (NFR-SEC-030, ci-cd.md "Required checks").

Usage: audit_deps.py [--report FILE]. Runs osv-scanner on the three lock files, or reads a saved
osv-scanner JSON report. Fails on a high or critical vulnerability for which a fixed version
exists; lists every other finding without failing.
"""

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
LOCK_FILES = ("uv.lock", "pnpm-lock.yaml", "Cargo.lock")
BLOCKING = {"HIGH", "CRITICAL"}
HIGH_SCORE = 7.0


def scan() -> dict[str, Any]:
    command = [str(ROOT / ".toolchains/bin/osv-scanner"), "scan", "source", "--format", "json"]
    for lock in LOCK_FILES:
        command += ["--lockfile", str(ROOT / lock)]
    # osv-scanner exits 1 when it finds any vulnerability; the decision is made below.
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode not in {0, 1}:
        raise SystemExit(f"audit_deps: osv-scanner failed: {result.stderr.strip()}")
    report: dict[str, Any] = json.loads(result.stdout)
    return report


def severity(package: dict[str, Any], vulnerability: dict[str, Any]) -> str:
    label = str(vulnerability.get("database_specific", {}).get("severity", "")).upper()
    if label:
        return label
    scores = [
        float(group["max_severity"])
        for group in package.get("groups", [])
        if vulnerability["id"] in group.get("ids", []) and group.get("max_severity")
    ]
    return "HIGH" if scores and max(scores) >= HIGH_SCORE else "UNKNOWN"


def has_fix(vulnerability: dict[str, Any]) -> bool:
    return any(
        "fixed" in event
        for affected in vulnerability.get("affected", [])
        for version_range in affected.get("ranges", [])
        for event in version_range.get("events", [])
    )


def findings(report: dict[str, Any]) -> tuple[list[str], list[str]]:
    blocking: list[str] = []
    others: list[str] = []
    for result in report.get("results", []):
        source = Path(result["source"]["path"]).name
        for package in result.get("packages", []):
            info = package["package"]
            for vulnerability in package.get("vulnerabilities", []):
                level = severity(package, vulnerability)
                fix = has_fix(vulnerability)
                line = (
                    f"{source}: {info['name']} {info['version']}: {vulnerability['id']} "
                    f"({level.lower()}, {'fix available' if fix else 'no fix yet'})"
                )
                (blocking if level in BLOCKING and fix else others).append(line)
    return blocking, others


def main(argv: list[str]) -> int:
    if len(argv) == 3 and argv[1] == "--report":
        report = json.loads(Path(argv[2]).read_text(encoding="utf-8"))
    else:
        report = scan()
    blocking, others = findings(report)
    for line in others:
        print(f"warning: {line}")
    for line in blocking:
        print(f"error: {line}")
    if not blocking:
        print("no high or critical vulnerability with an available fix")
    return 1 if blocking else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
