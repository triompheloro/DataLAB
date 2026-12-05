# SPDX-License-Identifier: AGPL-3.0-or-later
import pytest
from datalab_common import config
from datalab_query.executor.settings import QuerySettings


def load(**environ: str) -> QuerySettings:
    return config.load(QuerySettings, {"DL_BIND_NAME": "loopback", **environ})


@pytest.mark.req("NFR-PERF-013")
def test_the_defaults_are_the_figures_of_spike_s1() -> None:
    settings = load()
    limits = settings.executor_config()
    assert settings.per_user_limit < settings.workers  # one user cannot take every worker
    assert (limits.per_user_limit, limits.queue_limit) == (3, 64)
    assert limits.threads <= 6
    assert limits.memory_mb >= 400 * limits.threads
    assert limits.spill_mb >= 2048
    assert limits.storage_root == settings.storage_path


@pytest.mark.req("NFR-PERF-013")
@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("DL_QUERY_WORKER_THREADS", "7"),
        ("DL_QUERY_WORKER_THREADS", "0"),
        ("DL_QUERY_WORKER_MEMORY_MB", "1000"),  # under 400 MB for each of the 3 default threads
        ("DL_QUERY_WORKER_SPILL_MB", "1024"),
        ("DL_QUERY_WORKERS", "0"),
        ("DL_QUERY_PER_USER_LIMIT", "0"),
    ],
)
def test_a_figure_below_the_measured_floor_stops_the_service_from_starting(
    variable: str, value: str
) -> None:
    with pytest.raises(config.ConfigurationError) as raised:
        load(**{variable: value})
    assert variable in str(raised.value) or "DL_QUERY" in str(raised.value)
