# SPDX-License-Identifier: AGPL-3.0-or-later
"""Write docs/04-security/asvs.yaml from the official OWASP ASVS file (NFR-SEC-039).

Usage: asvs_generate.py SOURCE [OUTPUT]. SOURCE is the file the official repository publishes at
the pinned tag (see SOURCE_URL); OUTPUT defaults to docs/04-security/asvs.yaml. The text of every
requirement is copied from SOURCE, never written by hand. An entry already in OUTPUT keeps its
mapping (status, control, specification, tests, reason, exception), so that running this tool
again after a change of the file only refreshes what comes from the official text. A new
requirement enters with the status `gap`. The tool refuses a SOURCE whose checksum is not the
pinned one.
"""

import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Final

import asvs_file

ROOT: Final = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT: Final = ROOT / "docs/04-security/asvs.yaml"
VERSION: Final = "5.0.0"
TAG: Final = "v5.0.0"
SOURCE_URL: Final = (
    "https://raw.githubusercontent.com/OWASP/ASVS/v5.0.0/5.0/docs_en/"
    "OWASP_Application_Security_Verification_Standard_5.0.0_en.flat.json"
)
SOURCE_SHA256: Final = "8201b20eec2908c3380ac600c91c8ba746346fbb808859366abb232027532311"
LICENCE: Final = "CC BY-SA 4.0, https://creativecommons.org/licenses/by-sa/4.0/"
MAPPING_FIELDS: Final = (
    "status",
    "control",
    "spec",
    "requirements",
    "tests",
    "reason",
    "exception",
    "note",
)

HEADER: Final = """\
# OWASP ASVS level 2 mapping for DataLab (NFR-SEC-005, NFR-SEC-039).
#
# Source: the official OWASP Application Security Verification Standard, edition 5.0.0, file
#   https://raw.githubusercontent.com/OWASP/ASVS/v5.0.0/5.0/docs_en/OWASP_Application_Security_Verification_Standard_5.0.0_en.flat.json
# at the tag v5.0.0 of github.com/OWASP/ASVS. The text of each requirement is copied from it by
# `uv run --locked python tools/asvs_generate.py SOURCE`, never written by hand; the checksum of
# the source is below. The requirement text is (c) OWASP Foundation, licensed CC BY-SA 4.0
# (https://creativecommons.org/licenses/by-sa/4.0/): this file, a derivative of it, is shared under
# the same licence.
#
# Edition: 5.0.0, decided by the project owner (2026-12-05); it replaces the 4.0.3 named earlier.
# Scope: every requirement of level 1 and level 2 (253 of the 345 of the edition). Level 3 is not
# claimed (NFR-SEC-005).
#
# Format: restricted YAML that `tools/lint/asvs.py` reads without a YAML library. Comment lines,
# `key: <JSON value>` lines, then one `  - {<JSON object>}` line per chapter and per requirement.
#
# Entry of `requirements`:
#   id           the requirement, "V6.2.1"
#   level        1 or 2: the level at which the edition first asks for it
#   chapter      the chapter id, "V6", listed under `chapters`
#   text         the official text, copied
#   status       met | not_applicable | operator | gap
#   met              control (what DataLab does), spec (a document of docs/, with an optional
#                    #anchor), requirements (identifiers of the specification that it delivers),
#                    tests (each "path::name" of a test that exists and passes)
#   not_applicable   reason;  operator: reason (the operator's control, in the administrator guide)
#   gap              optionally exception: {"owner": "...", "expires": "YYYY-MM-DD"}
#   any status       optionally note: what is partly done, or the open question
#
# Rules checked by `just lint` (tools/lint/asvs.py, with negative fixtures in
# tools/lint/fixtures/asvs): one entry per level-1 and level-2 requirement, no duplicate,
# a known chapter and status, `met` with a control, an existing specification document, existing
# requirement identifiers and existing tests, `not_applicable` and `operator` with a reason, and
# a `gap` exception complete and not expired. The release gate of compliance.md fails the
# release while a `gap` has no valid exception (`asvs.py --release`); no statement of conformity
# is made before then.
"""

CHAPTER_SPECS: Final[dict[str, list[str]]] = {
    "V1": ["docs/04-security/application-security.md"],
    "V2": ["docs/04-security/application-security.md", "docs/04-security/authentication.md"],
    "V3": ["docs/04-security/application-security.md"],
    "V4": ["docs/04-security/application-security.md"],
    "V5": ["docs/04-security/application-security.md"],
    "V6": ["docs/04-security/authentication.md"],
    "V7": ["docs/04-security/authentication.md"],
    "V8": ["docs/04-security/authorization.md"],
    "V9": ["docs/04-security/authentication.md", "docs/04-security/secrets-and-crypto.md"],
    "V10": ["docs/04-security/authentication.md"],
    "V11": ["docs/04-security/secrets-and-crypto.md"],
    "V12": ["docs/04-security/secrets-and-crypto.md"],
    "V13": ["docs/04-security/application-security.md", "docs/02-architecture/deployment.md"],
    "V14": ["docs/04-security/privacy.md", "docs/04-security/secrets-and-crypto.md"],
    "V15": ["docs/04-security/application-security.md"],
    "V16": ["docs/04-security/audit.md"],
    "V17": ["docs/04-security/application-security.md"],
}


def generate(source: Path, existing: asvs_file.AsvsFile | None) -> asvs_file.AsvsFile:
    """The file for the official SOURCE, keeping the mapping of the entries of `existing`."""
    raw = source.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SOURCE_SHA256:
        raise SystemExit(f"{source}: not the file of the tag {TAG} (checksum differs)")
    official: list[dict[str, Any]] = json.loads(raw)["requirements"]
    kept = {entry["id"]: entry for entry in existing.requirements} if existing else {}
    chapters: dict[str, str] = {}
    entries: list[dict[str, Any]] = []
    for item in official:
        if item["L"] not in ("1", "2"):
            continue
        chapters.setdefault(item["chapter_id"], item["chapter_name"])
        entry: dict[str, Any] = {
            "id": item["req_id"],
            "level": int(item["L"]),
            "chapter": item["chapter_id"],
            "text": item["req_description"],
        }
        previous = kept.get(item["req_id"], {"status": "gap"})
        entry.update({key: previous[key] for key in MAPPING_FIELDS if key in previous})
        entries.append(entry)
    result = asvs_file.AsvsFile(header=HEADER.rstrip("\n").splitlines())
    result.values = {
        "asvs_version": VERSION,
        "level": 2,
        "source_tag": TAG,
        "source_url": SOURCE_URL,
        "source_sha256": SOURCE_SHA256,
        "licence": LICENCE,
        "requirement_count": len(entries),
    }
    result.chapters = [
        {"id": key, "name": name, "spec": CHAPTER_SPECS[key]} for key, name in chapters.items()
    ]
    result.requirements = entries
    return result


def main(argv: list[str]) -> int:
    if len(argv) not in (2, 3):
        print(__doc__, file=sys.stderr)
        return 2
    output = Path(argv[2]) if len(argv) == 3 else DEFAULT_OUTPUT
    existing = asvs_file.parse(output) if output.exists() else None
    output.write_text(asvs_file.render(generate(Path(argv[1]), existing)), encoding="utf-8")
    print(f"{output}: written")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
