# SPDX-License-Identifier: AGPL-3.0-or-later
"""Settings of the query service (query-engine.md, "Executor"; deployment.md, "Configuration").

The defaults and floors are the figures of spike S1 (provisional until a run on the reference
server): at most six threads per worker, at least 400 MB of memory per thread, at least 2 GB of
spill space per worker.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from datalab_common.config import (
    ConfigurationError,
    InvalidValueError,
    ServiceSettings,
    absolute_path,
    env,
)

from datalab_query.executor.service import ExecutorConfig

MAX_THREADS: Final = 6
MIN_MEMORY_MB_PER_THREAD: Final = 400
MIN_SPILL_MB: Final = 2048


def whole(low: int, high: int) -> Callable[[str], int]:
    def parse(raw: str) -> int:
        if not (raw.isascii() and raw.isdigit()) or not low <= int(raw) <= high:
            raise InvalidValueError(f"must be a whole number from {low} to {high}")
        return int(raw)

    return parse


def seconds(raw: str) -> float:
    try:
        value = float(raw)
    except ValueError:
        raise InvalidValueError("must be a number of seconds") from None
    if not 0 < value <= 86_400:
        raise InvalidValueError("must be more than 0 and at most 86400 seconds")
    return value


@dataclass(frozen=True, slots=True)
class QuerySettings(ServiceSettings):
    storage_path: Path = field(
        metadata=env(
            "DL_STORAGE_PATH",
            parse=absolute_path,
            default="/var/lib/datalab/storage",
            doc="Root of the file storage volume (extracts, uploads, models, outputs)",
        )
    )
    spill_path: Path = field(
        metadata=env(
            "DL_QUERY_SPILL_PATH",
            parse=absolute_path,
            default="/var/lib/datalab/query-spill",
            doc="Folder where each query worker spills what does not fit in its memory; local "
            "disk, emptied when the service starts",
        )
    )
    workers: int = field(
        metadata=env(
            "DL_QUERY_WORKERS",
            parse=whole(1, 256),
            default="4",
            doc="Number of query worker processes, each with its own DuckDB instance",
        )
    )
    threads: int = field(
        metadata=env(
            "DL_QUERY_WORKER_THREADS",
            parse=whole(1, MAX_THREADS),
            default="3",
            doc="Threads of each query worker: at most 6 (spike S1)",
        )
    )
    memory_mb: int = field(
        metadata=env(
            "DL_QUERY_WORKER_MEMORY_MB",
            parse=whole(1, 1_048_576),
            default="1200",
            doc="Memory limit of each query worker in MB: at least 400 for each thread; plan "
            "about 450 MB more per worker for the process itself",
        )
    )
    spill_mb: int = field(
        metadata=env(
            "DL_QUERY_WORKER_SPILL_MB",
            parse=whole(MIN_SPILL_MB, 10_485_760),
            default="2048",
            doc="Spill space of each query worker in MB: at least 2048",
        )
    )
    per_user_limit: int = field(
        metadata=env(
            "DL_QUERY_PER_USER_LIMIT",
            parse=whole(1, 256),
            default="3",
            doc="Queries one user may run at once; keep it below DL_QUERY_WORKERS so that one "
            "user cannot take every worker",
        )
    )
    queued_limit: int = field(
        metadata=env(
            "DL_QUERY_QUEUED_LIMIT",
            parse=whole(1, 100_000),
            default="64",
            doc="Queries one user may have waiting for a worker; beyond it a request is "
            "refused with too_many_queries",
        )
    )
    max_result_mb: int = field(
        metadata=env(
            "DL_QUERY_MAX_RESULT_MB",
            parse=whole(1, 1_048_576),
            default="1024",
            doc="Largest result of one query in MB; a query beyond it fails as too large",
        )
    )
    time_budget_seconds: float = field(
        metadata=env(
            "DL_QUERY_TIME_BUDGET_SECONDS",
            parse=seconds,
            default="300",
            doc="Longest a query may run before it is stopped",
        )
    )
    batch_rows: int = field(
        metadata=env(
            "DL_QUERY_BATCH_ROWS",
            parse=whole(1, 10_000_000),
            default="65536",
            doc="Rows of one Arrow record batch: a result larger than this is streamed in batches",
        )
    )

    def __post_init__(self) -> None:
        ServiceSettings.__post_init__(self)
        if self.memory_mb < MIN_MEMORY_MB_PER_THREAD * self.threads:
            raise ConfigurationError(
                [
                    "DL_QUERY_WORKER_MEMORY_MB: must be at least "
                    f"{MIN_MEMORY_MB_PER_THREAD} MB for each thread of DL_QUERY_WORKER_THREADS"
                ]
            )

    def executor_config(self) -> ExecutorConfig:
        return ExecutorConfig(
            storage_root=self.storage_path,
            spill_path=self.spill_path,
            workers=self.workers,
            threads=self.threads,
            memory_mb=self.memory_mb,
            spill_mb=self.spill_mb,
            per_user_limit=self.per_user_limit,
            queue_limit=self.queued_limit,
            max_result_bytes=self.max_result_mb * 1024 * 1024,
            time_budget_seconds=self.time_budget_seconds,
            batch_rows=self.batch_rows,
            cancel_grace_seconds=0.5,
        )
