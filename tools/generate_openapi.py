# SPDX-License-Identifier: AGPL-3.0-or-later
"""Write the OpenAPI description of the API service (repository.md, "Contracts"; #57).

The description comes from the application itself, built with settings that reach nothing; keys
are sorted so that a fresh generation of an unchanged API gives the same file.
"""

import json
import sys
import tempfile
from pathlib import Path

from datalab_api.app import build
from datalab_api.settings import ApiSettings
from datalab_common import config
from datalab_common.database import Database
from sqlalchemy.ext.asyncio import create_async_engine


def describe() -> dict[str, object]:
    with tempfile.TemporaryDirectory() as storage:
        settings = config.load(ApiSettings, {"DL_STORAGE_PATH": storage})
        # Never connected: building the application opens no connection.
        unused = Database(create_async_engine("postgresql+asyncpg://datalab@127.0.0.1:1/unused"))
        return build(settings, unused).openapi()


HEADER = "// SPDX-License-Identifier: AGPL-3.0-or-later\n"


def main(target: str) -> None:
    text = json.dumps(describe(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    Path(target).write_text(text, encoding="utf-8")


def add_licence_header(target: str) -> None:
    """The project licence on the first line of a generated TypeScript file (spdx_check)."""
    path = Path(target)
    text = path.read_text(encoding="utf-8")
    if not text.startswith(HEADER):
        path.write_text(HEADER + text, encoding="utf-8")


if __name__ == "__main__":
    if sys.argv[1] == "--licence-header":
        add_licence_header(sys.argv[2])
    else:
        main(sys.argv[1])
