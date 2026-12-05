# SPDX-License-Identifier: AGPL-3.0-or-later
"""A query service with small, fixed budgets."""

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from datalab_query.executor import ExecutorConfig, QueryService


@pytest.fixture
def storage(tmp_path: Path) -> Path:
    return tmp_path / "storage"


@pytest.fixture
def config(storage: Path, tmp_path: Path) -> ExecutorConfig:
    return ExecutorConfig(
        extract_root=storage,
        spill_path=tmp_path / "spill",
        workers=2,
        threads=1,
        memory_mb=400,
        spill_mb=2048,
        per_user_limit=4,
        time_budget_seconds=60.0,
        batch_rows=1000,
        cancel_grace_seconds=0.5,
    )


@pytest.fixture
def service(config: ExecutorConfig) -> Iterator[QueryService]:
    with QueryService(config) as running:
        yield running


@pytest.fixture
def one_worker(config: ExecutorConfig) -> Iterator[QueryService]:
    with QueryService(replace(config, workers=1)) as running:
        yield running
