# SPDX-License-Identifier: AGPL-3.0-or-later
"""The executor on real DuckDB workers and generated Parquet."""

import os
import signal
import time
import uuid
from dataclasses import replace
from pathlib import Path

import pyarrow as pa
import pytest
from datalab_common.errors import ConflictError, NotFoundError, PermissionDeniedError
from datalab_query.executor import ExecutorConfig, QueryService
from datalab_query.executor.errors import (
    QueryCancelledError,
    QueryTimeoutError,
    QueryTooLargeError,
    QueryWorkerLostError,
    TooManyQueriesError,
    explain,
)
from datalab_query.planner.plan import (
    Column,
    Compare,
    Filter,
    Literal,
    Project,
    ProjectItem,
    Scan,
    Sort,
    SortKey,
    Window,
)

from .helpers import OTHER_USER, context, make_extract, request, scan, sort_by_noise

ROWS = 2_500


def ordered(source_scan: Scan) -> Sort:
    return Sort(input=source_scan, keys=(SortKey(expression=Column(name="id")),))


def wait_until(condition: object, seconds: float = 20.0) -> None:
    deadline = time.monotonic() + seconds
    while not condition():  # type: ignore[operator]
        assert time.monotonic() < deadline, "condition not reached"
        time.sleep(0.01)


# --- Acceptance criterion 1: correct rows, Arrow batches, exact windows -------------------


@pytest.mark.req("NFR-PERF-013")
def test_a_plan_over_a_parquet_extract_returns_correct_rows_as_arrow_batches(
    service: QueryService, storage: Path
) -> None:
    source, _ = make_extract(storage, ROWS)
    plan = Sort(
        input=Project(
            input=Filter(
                input=scan(source),
                predicate=Compare(op="eq", left=Column(name="grp"), right=Literal(value=3)),
            ),
            items=(
                ProjectItem(expression=Column(name="id"), alias="id"),
                ProjectItem(expression=Column(name="value"), alias="value"),
            ),
        ),
        keys=(SortKey(expression=Column(name="id")),),
    )
    handle = service.submit(request(plan))
    batches = list(handle.batches())
    assert all(isinstance(batch, pa.RecordBatch) for batch in batches)
    assert len(batches) > 1  # 500 rows in batches of at most 1000 rows
    table = pa.Table.from_batches(batches)
    assert table.column("id").to_pylist() == list(range(3, ROWS, 5))
    assert table.column("value").to_pylist() == [i / 2 for i in range(3, ROWS, 5)]
    assert handle.row_count == ROWS // 5


@pytest.mark.req("NFR-PERF-013")
def test_a_large_result_is_streamed_in_batches_of_the_configured_size(
    service: QueryService, storage: Path
) -> None:
    source, _ = make_extract(storage, ROWS)
    handle = service.submit(request(ordered(scan(source, "id"))))
    sizes = [batch.num_rows for batch in handle.batches()]
    assert sum(sizes) == ROWS
    assert max(sizes) <= 1000
    assert len(sizes) >= 3


@pytest.mark.req("NFR-PERF-013")
@pytest.mark.parametrize(
    ("offset", "limit", "expected"),
    [
        (0, 10, range(0, 10)),
        (1_234, 7, range(1_234, 1_241)),
        (ROWS - 3, 10, range(ROWS - 3, ROWS)),
        (ROWS + 5, 10, range(0)),
    ],
)
def test_a_row_window_returns_exactly_the_requested_rows(
    service: QueryService, storage: Path, offset: int, limit: int, expected: range
) -> None:
    source, _ = make_extract(storage, ROWS)
    handle = service.submit(
        request(ordered(scan(source, "id")), window=Window(offset=offset, limit=limit))
    )
    assert handle.table().column("id").to_pylist() == list(expected)


@pytest.mark.req("NFR-PERF-013")
def test_the_result_carries_the_datalab_metadata_of_the_result_format(
    service: QueryService, storage: Path
) -> None:
    source, _ = make_extract(storage, 100)
    query_id = uuid.uuid4()
    table = service.submit(request(scan(source, "id", "label"), query_id=query_id)).table()
    import json

    meta = json.loads(table.schema.metadata[b"datalab"])
    assert meta["query_id"] == str(query_id)
    assert meta["row_count"] == 100
    assert meta["columns"] == [{"name": "id", "type": "integer"}, {"name": "label", "type": "text"}]
    assert meta["dataset_versions"] == {str(source.dataset_id): 1}
    assert (meta["truncated"], meta["from_cache"], meta["depends_on_viewer"]) == (
        False,
        False,
        False,
    )


@pytest.mark.req("NFR-PERF-013")
def test_a_plan_that_reads_outside_its_extract_is_refused_and_the_service_continues(
    service: QueryService, storage: Path
) -> None:
    source, _ = make_extract(storage, 10)
    hostile = source.model_copy(update={"files": ("uploads/ws/file/original",)})
    with pytest.raises(PermissionDeniedError):
        service.submit(request(Scan(source=hostile))).table()
    assert service.submit(request(scan(source, "id"))).table().num_rows == 10


# --- Acceptance criterion 2: budgets, failing alone ------------------------------------------


@pytest.mark.req("NFR-PERF-013")
@pytest.mark.req("NFR-REL-002")
def test_a_query_over_its_memory_budget_fails_naming_memory_and_the_next_one_succeeds(
    config: ExecutorConfig, storage: Path
) -> None:
    source, _ = make_extract(storage, 1_200_000, wide=True)
    small = replace(config, workers=1, memory_mb=100, spill_mb=1)
    with QueryService(small) as service:
        with pytest.raises(QueryTooLargeError) as raised:
            service.submit(request(sort_by_noise(source))).table()
        assert raised.value.cause == "memory"
        assert "memory" in explain(raised.value, "en")
        assert "mémoire" in explain(raised.value, "fr")
        assert (
            service.submit(request(scan(source, "id"), window=None)).table().num_rows == 1_200_000
        )


@pytest.mark.req("NFR-PERF-013")
@pytest.mark.req("NFR-REL-002")
def test_a_query_over_its_spill_allowance_fails_naming_the_spill_space(
    config: ExecutorConfig, storage: Path
) -> None:
    source, _ = make_extract(storage, 1_200_000, wide=True)
    small = replace(config, workers=1, memory_mb=100, spill_mb=20)
    with QueryService(small) as service:
        with pytest.raises(QueryTooLargeError) as raised:
            service.submit(request(sort_by_noise(source))).table()
        assert raised.value.cause == "spill"
        assert "temporary disk" in explain(raised.value, "en")
        assert (
            service.submit(request(scan(source, "id"), window=Window(offset=0, limit=5)))
            .table()
            .num_rows
            == 5
        )


@pytest.mark.req("NFR-PERF-013")
@pytest.mark.req("NFR-REL-002")
def test_a_failing_query_does_not_disturb_one_running_beside_it(
    config: ExecutorConfig, storage: Path
) -> None:
    big, _ = make_extract(storage, 1_200_000, wide=True)
    small, _ = make_extract(storage, 1_000)
    with QueryService(replace(config, memory_mb=100, spill_mb=1)) as service:
        failing = service.submit(request(sort_by_noise(big)))
        beside = service.submit(request(ordered(scan(small, "id"))))
        assert beside.table().num_rows == 1_000
        with pytest.raises(QueryTooLargeError):
            failing.table()


@pytest.mark.req("NFR-PERF-013")
def test_a_query_over_its_time_budget_fails_naming_the_time_and_frees_the_worker(
    one_worker: QueryService, storage: Path
) -> None:
    source, _ = make_extract(storage, 1_200_000, wide=True)
    started = time.monotonic()
    with pytest.raises(QueryTimeoutError) as raised:
        one_worker.submit(request(sort_by_noise(source), time_budget_seconds=0.3)).table()
    assert time.monotonic() - started < 3.0
    assert "time budget" in explain(raised.value, "en")
    assert (
        one_worker.submit(request(scan(source, "id"), window=Window(offset=0, limit=3)))
        .table()
        .num_rows
        == 3
    )


# --- Acceptance criterion 3: cancellation ------------------------------------------------------


@pytest.mark.req("NFR-USE-007")
def test_cancelling_a_running_query_stops_it_within_a_second_and_frees_its_worker(
    one_worker: QueryService, storage: Path
) -> None:
    source, _ = make_extract(storage, 1_200_000, wide=True)
    query_id = uuid.uuid4()
    handle = one_worker.submit(request(sort_by_noise(source), query_id=query_id))
    wait_until(lambda: handle.running)
    time.sleep(0.2)
    asked = time.monotonic()
    one_worker.cancel(query_id, context())
    with pytest.raises(QueryCancelledError):
        handle.table()
    assert time.monotonic() - asked < 1.0
    wait_until(lambda: one_worker.idle_workers == 1)
    assert one_worker.worker_pids() == one_worker.worker_pids()
    assert (
        one_worker.submit(request(scan(source, "id"), window=Window(offset=0, limit=2)))
        .table()
        .num_rows
        == 2
    )


@pytest.mark.req("NFR-USE-007")
def test_the_worker_is_reused_after_a_cancellation_not_replaced(
    one_worker: QueryService, storage: Path
) -> None:
    source, _ = make_extract(storage, 1_200_000, wide=True)
    before = one_worker.worker_pids()
    handle = one_worker.submit(request(sort_by_noise(source)))
    wait_until(lambda: handle.running)
    time.sleep(0.2)
    handle.close()
    with pytest.raises(QueryCancelledError):
        handle.table()
    wait_until(lambda: one_worker.idle_workers == 1)
    assert one_worker.worker_pids() == before


@pytest.mark.req("NFR-USE-007")
def test_a_client_disconnect_cancels_the_query(one_worker: QueryService, storage: Path) -> None:
    source, _ = make_extract(storage, 1_200_000, wide=True)
    handle = one_worker.submit(request(sort_by_noise(source)))
    wait_until(lambda: handle.running)
    asked = time.monotonic()
    one_worker.disconnect(handle.query_id, context())
    with pytest.raises(QueryCancelledError) as raised:
        handle.table()
    assert raised.value.reason == "disconnect"
    assert time.monotonic() - asked < 1.0


@pytest.mark.req("NFR-USE-007")
def test_a_queued_query_can_be_cancelled_before_it_starts(
    one_worker: QueryService, storage: Path
) -> None:
    source, _ = make_extract(storage, 1_200_000, wide=True)
    blocker = one_worker.submit(request(sort_by_noise(source)))
    wait_until(lambda: blocker.running)
    queued = one_worker.submit(request(scan(source, "id")))
    one_worker.cancel(queued.query_id, context())
    with pytest.raises(QueryCancelledError):
        queued.table()
    blocker.close()


@pytest.mark.req("NFR-USE-007")
def test_only_the_owner_can_cancel_a_query_and_others_learn_nothing(
    one_worker: QueryService, storage: Path
) -> None:
    source, _ = make_extract(storage, 1_200_000, wide=True)
    handle = one_worker.submit(request(sort_by_noise(source)))
    wait_until(lambda: handle.running)
    with pytest.raises(NotFoundError):
        one_worker.cancel(handle.query_id, context(OTHER_USER))
    with pytest.raises(NotFoundError):
        one_worker.cancel(uuid.uuid4(), context())
    assert handle.running
    handle.close()


@pytest.mark.req("NFR-USE-007")
def test_a_query_id_in_flight_cannot_be_reused(one_worker: QueryService, storage: Path) -> None:
    source, _ = make_extract(storage, 1_200_000, wide=True)
    first = one_worker.submit(request(sort_by_noise(source)))
    with pytest.raises(ConflictError):
        one_worker.submit(request(scan(source, "id"), query_id=first.query_id))
    first.close()


# --- Acceptance criterion 4: admission on real workers ---------------------------------------


@pytest.mark.req("NFR-PERF-013")
def test_with_every_worker_busy_an_interactive_query_starts_before_a_queued_refresh(
    one_worker: QueryService, storage: Path
) -> None:
    source, _ = make_extract(storage, 1_200_000, wide=True)
    blocker = one_worker.submit(request(sort_by_noise(source)))
    wait_until(lambda: blocker.running)
    refresh = one_worker.submit(request(scan(source, "id"), priority="refresh", user=OTHER_USER))
    interactive = one_worker.submit(request(scan(source, "id"), window=Window(offset=0, limit=1)))
    blocker.close()
    interactive.table()
    refresh.table()
    assert one_worker.start_order == [blocker.query_id, interactive.query_id, refresh.query_id]


@pytest.mark.req("NFR-PERF-013")
def test_a_user_over_the_concurrency_limit_is_refused_while_another_user_is_served(
    config: ExecutorConfig, storage: Path
) -> None:
    source, _ = make_extract(storage, 1_200_000, wide=True)
    with QueryService(replace(config, workers=1, per_user_limit=2)) as service:
        held = [service.submit(request(sort_by_noise(source))) for _ in range(2)]
        with pytest.raises(TooManyQueriesError):
            service.submit(request(scan(source, "id")))
        other = service.submit(
            request(scan(source, "id"), user=OTHER_USER, window=Window(offset=0, limit=1))
        )
        for handle in held:
            handle.close()
        assert other.table().num_rows == 1


@pytest.mark.req("NFR-PERF-013")
def test_the_queries_of_a_page_run_together(service: QueryService, storage: Path) -> None:
    source, _ = make_extract(storage, 1_000)
    page = [request(ordered(scan(source, "id"))) for _ in range(2)]
    handles = service.submit_group(page)
    assert [handle.table().num_rows for handle in handles] == [1_000, 1_000]
    assert set(service.start_order[-2:]) == {item.query_id for item in page}


# --- Acceptance criterion 5: a killed worker ---------------------------------------------------


@pytest.mark.req("NFR-REL-002")
def test_a_worker_killed_during_a_query_is_replaced_and_the_caller_gets_a_clear_error(
    one_worker: QueryService, storage: Path
) -> None:
    source, _ = make_extract(storage, 1_200_000, wide=True)
    (pid,) = one_worker.worker_pids()
    handle = one_worker.submit(request(sort_by_noise(source)))
    wait_until(lambda: handle.running)
    os.kill(pid, signal.SIGKILL)
    with pytest.raises(QueryWorkerLostError) as raised:
        handle.table()
    assert "worker" in explain(raised.value, "en")
    result = one_worker.submit(
        request(scan(source, "id"), window=Window(offset=0, limit=4))
    ).table()
    assert result.num_rows == 4
    assert one_worker.worker_pids() != [pid]


@pytest.mark.req("NFR-REL-002")
def test_a_worker_that_does_not_answer_a_cancellation_is_killed_and_replaced(
    config: ExecutorConfig, storage: Path
) -> None:
    source, _ = make_extract(storage, 1_000)
    with QueryService(replace(config, workers=1)) as service:
        (pid,) = service.worker_pids()
        os.kill(pid, signal.SIGSTOP)  # frozen: it cannot hear the cancellation
        handle = service.submit(request(scan(source, "id")))
        wait_until(lambda: handle.running)
        service.cancel(handle.query_id, context())
        with pytest.raises(QueryCancelledError):
            handle.table()
        assert (
            service.submit(request(scan(source, "id"), window=Window(offset=0, limit=1)))
            .table()
            .num_rows
            == 1
        )
        assert service.worker_pids() != [pid]
