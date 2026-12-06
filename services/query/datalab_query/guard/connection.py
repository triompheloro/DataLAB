# SPDX-License-Identifier: AGPL-3.0-or-later
"""The locked-down DuckDB connection: the second barrier behind the user SQL guard
(query-engine.md, "User SQL guard"; NFR-SEC-007).

The guard never lets user SQL text reach an engine, so this connection is what holds if the guard
has a hole: it reads the extract folder and its own spill folder and nothing else, reaches no
network, loads and installs no extension, and its configuration cannot be changed afterwards.
"""

import contextlib
import tempfile
from collections.abc import Sequence
from pathlib import Path

import duckdb


def locked_connection(
    storage_root: Path,
    *,
    threads: int = 1,
    memory_mb: int = 400,
    spill_path: Path | None = None,
    spill_mb: int = 2048,
    allowed: Sequence[Path] | None = None,
) -> duckdb.DuckDBPyConnection:
    """An in-memory connection that may read `storage_root` (or only the folders of `allowed`,
    which a caller that knows what a plan reads narrows it to), and nothing else, for good.

    The order matters: the folders are allowed first, external access is switched off, and the
    configuration is locked last, so no later statement can undo any of it."""
    spill = spill_path or Path(tempfile.gettempdir()) / "datalab-guard-spill"
    spill.mkdir(parents=True, exist_ok=True)
    engine = duckdb.connect(
        ":memory:",
        config={
            "threads": threads,
            "memory_limit": f"{memory_mb}MB",
            "temp_directory": str(spill),
            "max_temp_directory_size": f"{spill_mb}MB",
            "autoinstall_known_extensions": False,
            "autoload_known_extensions": False,
        },
    )
    try:
        engine.execute(
            "SET allowed_directories=?",
            [[*(str(item.resolve()) for item in allowed or [storage_root]), str(spill)]],
        )
        engine.execute("SET enable_external_access=false")
        engine.execute("SET lock_configuration=true")
    except BaseException:
        with contextlib.suppress(duckdb.Error):
            engine.close()
        raise
    return engine
