# SPDX-License-Identifier: AGPL-3.0-or-later
"""A query service with small, fixed budgets."""

import shutil
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from datalab_query.executor import ExecutorConfig, QueryService
from datalab_query.planner.plan import ExtractSource

from .helpers import make_extract


@pytest.fixture
def storage(tmp_path: Path) -> Path:
    return tmp_path / "storage"


@pytest.fixture
def config(storage: Path, tmp_path: Path) -> ExecutorConfig:
    return ExecutorConfig(
        storage_root=storage,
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


BIG_ROWS = 3_000_000


@pytest.fixture(scope="session")
def big(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[ExtractSource, Path]]:
    """One 3 million row extract (about 135 MB), shared by the tests that need a query to run
    for a while, and removed afterwards."""
    root = tmp_path_factory.mktemp("big")
    source, _ = make_extract(root, BIG_ROWS, wide=True)
    yield source, root
    shutil.rmtree(root, ignore_errors=True)


@pytest.fixture
def big_config(config: ExecutorConfig, big: tuple[ExtractSource, Path]) -> ExecutorConfig:
    return replace(config, storage_root=big[1])


@pytest.fixture
def heavy_one_worker(big_config: ExecutorConfig) -> Iterator[QueryService]:
    with QueryService(replace(big_config, workers=1)) as running:
        yield running
