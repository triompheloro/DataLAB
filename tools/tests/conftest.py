# SPDX-License-Identifier: AGPL-3.0-or-later
"""The tools are scripts, not packages: make them importable by their tests."""

import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
for folder in (TOOLS, TOOLS / "ci", TOOLS / "lint"):
    sys.path.insert(0, str(folder))
