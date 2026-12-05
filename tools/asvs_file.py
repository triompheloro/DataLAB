# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reading and writing docs/04-security/asvs.yaml (NFR-SEC-039).

The file is YAML restricted to what a reader without a YAML library can take: comment lines,
`key: <JSON value>` lines, and under `chapters:` and `requirements:` one `  - {<JSON object>}` line
per entry. JSON values are YAML values, so any YAML tool reads the file as well.
"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

KEY_LINE = re.compile(r"^([a-z0-9_]+):(?:\s+(.*?))?\s*(?:#.*)?$")
ENTRY_LINE = re.compile(r"^  - (\{.*\})\s*$")
LISTS = ("chapters", "requirements")


@dataclass
class AsvsFile:
    """What the file holds; `lines` maps each entry's identity to its line number."""

    header: list[str] = field(default_factory=list)
    values: dict[str, Any] = field(default_factory=dict)
    chapters: list[dict[str, Any]] = field(default_factory=list)
    requirements: list[dict[str, Any]] = field(default_factory=list)
    lines: dict[str, int] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)


def parse(path: Path) -> AsvsFile:
    """Read the file; what cannot be read is a problem of the result, never an exception."""
    parsed = AsvsFile()
    current = ""
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        if line.startswith("#"):
            parsed.header.append(line)
            continue
        entry = ENTRY_LINE.match(line)
        if entry is not None and current in LISTS:
            try:
                value = json.loads(entry.group(1))
            except json.JSONDecodeError as error:
                parsed.problems.append(f"{path.name}:{number}: not a JSON entry ({error.msg})")
                continue
            getattr(parsed, current).append(value)
            parsed.lines[f"{current}:{len(getattr(parsed, current)) - 1}"] = number
            continue
        key = KEY_LINE.match(line)
        if key is None:
            parsed.problems.append(f"{path.name}:{number}: line not understood")
            continue
        current = key.group(1)
        parsed.lines[current] = number
        if current in LISTS:
            continue
        try:
            parsed.values[current] = json.loads(key.group(2) or "null")
        except json.JSONDecodeError:
            parsed.problems.append(f"{path.name}:{number}: the value of {current} is not JSON")
    return parsed


def render(parsed: AsvsFile) -> str:
    """The text of the file: the header, the values, then one line per chapter and requirement."""
    out = list(parsed.header)
    out.append("")
    for key, value in parsed.values.items():
        out.append(f"{key}: {json.dumps(value, ensure_ascii=False)}")
    for name in LISTS:
        out.append("")
        out.append(f"{name}:")
        out.extend(
            f"  - {json.dumps(entry, ensure_ascii=False)}" for entry in getattr(parsed, name)
        )
    return "\n".join(out) + "\n"
