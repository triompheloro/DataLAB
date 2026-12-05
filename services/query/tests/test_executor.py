# SPDX-License-Identifier: AGPL-3.0-or-later
"""The executor on real DuckDB workers and generated Parquet."""

import os
import signal
import time
import uuid
from dataclasses import replace
from pathlib import Path

import pyarrow as pa  # type: ignore[import-untyped]  # pyarrow ships no type stubs
import pytest
from datalab_common.errors import (
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ValidationFailedError,
)
from datalab_query.executor import ExecutorConfig, QueryService
from datalab_query.executor.errors import (
    QueryCancelledError,
    QueryTimeoutError,
    QueryTooLargeError,
    QueryWorkerLostError,
    TooManyQueriesError,
    explain,
)
from datalab_query.executor.worker import classify
from datalab_query.planner.plan import (
    Column,
    Compare,
    ExtractSource,
    Filter,
    Literal,
    Project,
    ProjectItem,
    Scan,
    Sort,
    SortKey,
    Window,
)
from pydantic import ValidationError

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
    big_config: ExecutorConfig, big: tuple[ExtractSource, Path]
) -> None:
    source, _root = big
    small = replace(big_config, workers=1, memory_mb=40)
    with QueryService(small) as service:
        with pytest.raises(QueryTooLargeError) as raised:
            service.submit(request(sort_by_noise(source))).table()
        assert raised.value.cause == "memory"
        assert "memory" in explain(raised.value, "en")
        assert "mémoire" in explain(raised.value, "fr")
        narrow = request(scan(source, "id"), window=Window(offset=0, limit=5))
        assert service.submit(narrow).table().num_rows == 5


@pytest.mark.req("NFR-PERF-013")
@pytest.mark.req("NFR-REL-002")
def test_an_engine_spill_limit_error_is_reported_as_the_spill_space_and_not_as_memory() -> None:
    # DuckDB's own wording (1.5) when `max_temp_directory_size` is reached. The engine does not
    # reach that limit on this machine's small test data (sorts stay under the memory floor and
    # fail as memory), so the classification is tested on the message, and the translation
    # to the caller's error and sentence on the service.
    message = (
        "Out of Memory Error: failed to offload data block of size 256.0 KiB (1.0 MiB/1.0 MiB "
        "used).\nThis limit was set by the 'max_temp_directory_size' setting."
    )
    assert classify(RuntimeError(message)) == "spill"
    assert classify(RuntimeError("Out of Memory Error: failed to allocate data")) == "memory"
    error = QueryTooLargeError("spill")
    assert "temporary disk" in explain(error, "en")
    assert "disque temporaire" in explain(error, "fr")
    assert (error.code, error.status) == ("query_too_large", 422)


@pytest.mark.req("NFR-PERF-013")
@pytest.mark.req("NFR-REL-002")
def test_a_failing_query_does_not_disturb_one_running_beside_it(
    big_config: ExecutorConfig, big: tuple[ExtractSource, Path], storage: Path
) -> None:
    source, _root = big
    # One worker of two has the memory of a 40 MB budget, so the big sort fails whichever takes
    # it; the small query beside it succeeds.
    with QueryService(replace(big_config, memory_mb=40)) as service:
        failing = service.submit(request(sort_by_noise(source)))
        beside = service.submit(request(scan(source, "id"), window=Window(offset=0, limit=10)))
        assert beside.table().num_rows == 10
        with pytest.raises(QueryTooLargeError):
            failing.table()
        assert service.idle_workers == 2


@pytest.mark.req("NFR-PERF-013")
def test_a_query_over_its_time_budget_fails_naming_the_time_and_frees_the_worker(
    heavy_one_worker: QueryService, big: tuple[ExtractSource, Path]
) -> None:
    source, _root = big
    started = time.monotonic()
    with pytest.raises(QueryTimeoutError) as raised:
        heavy_one_worker.submit(request(sort_by_noise(source), time_budget_seconds=0.3)).table()
    assert time.monotonic() - started < 3.0
    assert "time budget" in explain(raised.value, "en")
    assert (
        heavy_one_worker.submit(request(scan(source, "id"), window=Window(offset=0, limit=3)))
        .table()
        .num_rows
        == 3
    )


# --- Acceptance criterion 3: cancellation ------------------------------------------------------


@pytest.mark.req("NFR-USE-007")
def test_cancelling_a_running_query_stops_it_within_a_second_and_frees_its_worker(
    heavy_one_worker: QueryService, big: tuple[ExtractSource, Path]
) -> None:
    source, _root = big
    query_id = uuid.uuid4()
    pids_before = heavy_one_worker.worker_pids()
    handle = heavy_one_worker.submit(request(sort_by_noise(source), query_id=query_id))
    wait_until(lambda: handle.running)
    time.sleep(0.2)
    asked = time.monotonic()
    heavy_one_worker.cancel(query_id, context())
    with pytest.raises(QueryCancelledError):
        handle.table()
    assert time.monotonic() - asked < 1.0
    wait_until(lambda: heavy_one_worker.idle_workers == 1)
    assert heavy_one_worker.worker_pids() == pids_before
    assert (
        heavy_one_worker.submit(request(scan(source, "id"), window=Window(offset=0, limit=2)))
        .table()
        .num_rows
        == 2
    )


@pytest.mark.req("NFR-USE-007")
def test_the_worker_is_reused_after_a_cancellation_not_replaced(
    heavy_one_worker: QueryService, big: tuple[ExtractSource, Path]
) -> None:
    source, _root = big
    before = heavy_one_worker.worker_pids()
    handle = heavy_one_worker.submit(request(sort_by_noise(source)))
    wait_until(lambda: handle.running)
    time.sleep(0.2)
    handle.close()
    with pytest.raises(QueryCancelledError):
        handle.table()
    wait_until(lambda: heavy_one_worker.idle_workers == 1)
    assert heavy_one_worker.worker_pids() == before


@pytest.mark.req("NFR-USE-007")
def test_a_client_disconnect_cancels_the_query(
    heavy_one_worker: QueryService, big: tuple[ExtractSource, Path]
) -> None:
    source, _root = big
    handle = heavy_one_worker.submit(request(sort_by_noise(source)))
    wait_until(lambda: handle.running)
    asked = time.monotonic()
    heavy_one_worker.disconnect(handle.query_id, context())
    with pytest.raises(QueryCancelledError) as raised:
        handle.table()
    assert raised.value.reason == "disconnect"
    assert time.monotonic() - asked < 1.0


@pytest.mark.req("NFR-USE-007")
def test_a_queued_query_can_be_cancelled_before_it_starts(
    heavy_one_worker: QueryService, big: tuple[ExtractSource, Path]
) -> None:
    source, _root = big
    blocker = heavy_one_worker.submit(request(sort_by_noise(source)))
    wait_until(lambda: blocker.running)
    queued = heavy_one_worker.submit(request(scan(source, "id")))
    heavy_one_worker.cancel(queued.query_id, context())
    with pytest.raises(QueryCancelledError):
        queued.table()
    blocker.close()


@pytest.mark.req("NFR-USE-007")
def test_only_the_owner_can_cancel_a_query_and_others_learn_nothing(
    heavy_one_worker: QueryService, big: tuple[ExtractSource, Path]
) -> None:
    source, _root = big
    handle = heavy_one_worker.submit(request(sort_by_noise(source)))
    wait_until(lambda: handle.running)
    with pytest.raises(NotFoundError):
        heavy_one_worker.cancel(handle.query_id, context(OTHER_USER))
    with pytest.raises(NotFoundError):
        heavy_one_worker.cancel(uuid.uuid4(), context())
    assert handle.running
    handle.close()


@pytest.mark.req("NFR-USE-007")
def test_a_query_id_in_flight_cannot_be_reused(
    heavy_one_worker: QueryService, big: tuple[ExtractSource, Path]
) -> None:
    source, _root = big
    first = heavy_one_worker.submit(request(sort_by_noise(source)))
    with pytest.raises(ConflictError):
        heavy_one_worker.submit(request(scan(source, "id"), query_id=first.query_id))
    first.close()


# --- Acceptance criterion 4: admission on real workers ---------------------------------------


@pytest.mark.req("NFR-PERF-013")
def test_with_every_worker_busy_an_interactive_query_starts_before_a_queued_refresh(
    heavy_one_worker: QueryService, big: tuple[ExtractSource, Path]
) -> None:
    source, _root = big
    blocker = heavy_one_worker.submit(request(sort_by_noise(source)))
    wait_until(lambda: blocker.running)
    refresh = heavy_one_worker.submit(
        request(scan(source, "id"), priority="refresh", user=OTHER_USER)
    )
    interactive = heavy_one_worker.submit(
        request(scan(source, "id"), window=Window(offset=0, limit=1))
    )
    blocker.close()
    interactive.table()
    refresh.table()
    assert heavy_one_worker.start_order == [
        blocker.query_id,
        interactive.query_id,
        refresh.query_id,
    ]


@pytest.mark.req("NFR-PERF-013")
def test_a_user_at_the_running_limit_waits_and_one_over_the_queue_cap_is_refused(
    big_config: ExecutorConfig, big: tuple[ExtractSource, Path]
) -> None:
    source, _root = big
    limits = replace(big_config, workers=2, per_user_limit=1, queue_limit=1)
    with QueryService(limits) as service:
        running = service.submit(request(sort_by_noise(source)))
        wait_until(lambda: running.running)
        waiting = service.submit(request(sort_by_noise(source)))
        with pytest.raises(TooManyQueriesError):
            service.submit(request(scan(source, "id")))
        # The user holds one worker; the other one serves somebody else at once.
        narrow = request(scan(source, "id"), user=OTHER_USER, window=Window(offset=0, limit=1))
        assert service.submit(narrow).table().num_rows == 1
        assert not waiting.running  # still waiting for the user's own running query
        running.close()
        waiting.close()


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
    heavy_one_worker: QueryService, big: tuple[ExtractSource, Path], big_config: ExecutorConfig
) -> None:
    spill = big_config.spill_path
    source, _root = big
    (pid,) = heavy_one_worker.worker_pids()
    handle = heavy_one_worker.submit(request(sort_by_noise(source)))
    wait_until(lambda: handle.running)
    os.kill(pid, signal.SIGKILL)
    with pytest.raises(QueryWorkerLostError) as raised:
        handle.table()
    assert "worker" in explain(raised.value, "en")
    result = heavy_one_worker.submit(
        request(scan(source, "id"), window=Window(offset=0, limit=4))
    ).table()
    assert result.num_rows == 4
    assert heavy_one_worker.worker_pids() != [pid]
    assert not list(spill.glob(f"worker-*-{pid}"))  # the killed worker's spill is removed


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


# --- Smoke performance (the full benchmark is WP-M2-22) --------------------------------------


@pytest.mark.req("NFR-PERF-006")
def test_a_window_of_a_filtered_sorted_view_of_half_a_million_rows_comes_back_quickly(
    service: QueryService, storage: Path
) -> None:
    source, _ = make_extract(storage, 500_000)
    plan = Sort(
        input=Filter(
            input=scan(source, "id", "value", "grp"),
            predicate=Compare(op="lt", left=Column(name="grp"), right=Literal(value=0)),
        ),
        keys=(SortKey(expression=Column(name="id")),),
    )
    started = time.monotonic()
    first = service.submit(
        request(ordered(scan(source, "id", "value")), window=Window(offset=400_000, limit=100))
    )
    assert first.table().column("id").to_pylist() == list(range(400_000, 400_100))
    assert service.submit(request(plan)).table().num_rows == 0
    assert time.monotonic() - started < 5.0  # a smoke bound, not the 300 ms target (WP-M2-22)


@pytest.mark.req("NFR-PERF-013")
def test_a_request_without_a_security_context_is_not_a_request() -> None:
    from datalab_query.planner.plan import QueryRequest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        QueryRequest.model_validate(
            {
                "query_id": str(uuid.uuid4()),
                "plan": {"node": "values", "columns": ["a"], "rows": []},
            }
        )


@pytest.mark.req("NFR-REL-002")
def test_a_plan_naming_a_missing_column_is_a_validation_error_not_a_server_error(
    service: QueryService, storage: Path
) -> None:
    source, _ = make_extract(storage, 10)
    with pytest.raises(ValidationFailedError):
        service.submit(request(scan(source, "no_such_column"))).table()
    assert service.submit(request(scan(source, "id"))).table().num_rows == 10


@pytest.mark.req("NFR-REL-002")
def test_a_comparison_of_unlike_types_is_a_validation_error_not_a_server_error(
    service: QueryService, storage: Path
) -> None:
    source, _ = make_extract(storage, 10)
    plan = Filter(
        input=scan(source),
        predicate=Compare(op="eq", left=Column(name="label"), right=Literal(value=5)),
    )
    with pytest.raises(ValidationFailedError):
        service.submit(request(plan)).table()
    assert service.submit(request(scan(source, "id"))).table().num_rows == 10


# --- Values that JSON cannot carry ---------------------------------------------------------------


@pytest.mark.req("NFR-PERF-013")
@pytest.mark.parametrize("value", [float("inf"), float("-inf"), float("nan")])
def test_a_non_finite_literal_is_refused_and_never_becomes_null(
    service: QueryService, storage: Path, value: float
) -> None:
    source, _ = make_extract(storage, 10)
    predicate = Compare(op="gt", left=Column(name="value"), right=Literal(value=1.0))
    # Built the proper way, the plan is refused ...
    with pytest.raises(ValidationError):
        Literal(value=value)
    # ... and one forced past validation is refused by the service before any worker sees it.
    forced = Literal.model_construct(kind="literal", value=value)
    plan = Filter(input=scan(source), predicate=predicate.model_copy(update={"right": forced}))
    with pytest.raises(ValidationFailedError):
        service.submit(request(plan))
    assert service.submit(request(scan(source, "id"))).table().num_rows == 10


# --- Flow control: a result nobody reads --------------------------------------------------------


@pytest.mark.req("NFR-PERF-013")
@pytest.mark.req("NFR-REL-002")
def test_a_result_nobody_reads_is_bounded_then_dropped_and_the_service_stays_healthy(
    big_config: ExecutorConfig, big: tuple[ExtractSource, Path]
) -> None:
    source, _root = big
    tiny = replace(
        big_config, workers=1, batch_rows=1000, buffer_batches=2, consumer_idle_seconds=0.5
    )
    with QueryService(tiny) as service:
        abandoned = service.submit(request(scan(source, "id", "value")))  # 3 million rows
        wait_until(lambda: abandoned._items.qsize() >= 3)  # schema and 2 batches, no more
        time.sleep(0.3)
        assert abandoned._items.qsize() <= 3  # the worker waits for credits, nothing piles up
        wait_until(lambda: service.idle_workers == 1)  # dropped after the idle time
        assert abandoned._items.qsize() == 1  # only the error is left
        with pytest.raises(QueryCancelledError) as raised:
            abandoned.table()
        assert raised.value.reason == "abandoned"
        other = request(scan(source, "id"), window=Window(offset=0, limit=3))
        assert service.submit(other).table().num_rows == 3


@pytest.mark.req("NFR-PERF-013")
def test_a_reader_that_keeps_reading_gets_every_batch_through_the_credit_window(
    big_config: ExecutorConfig, big: tuple[ExtractSource, Path]
) -> None:
    source, _root = big
    with QueryService(replace(big_config, workers=1, buffer_batches=2, batch_rows=1000)) as service:
        plan = ordered(scan(source, "id"))
        handle = service.submit(request(plan, window=Window(offset=0, limit=20_000)))
        assert handle.table().column("id").to_pylist() == list(range(20_000))


@pytest.mark.req("NFR-PERF-013")
def test_a_result_over_the_size_limit_fails_as_too_large_and_the_worker_is_free(
    big_config: ExecutorConfig, big: tuple[ExtractSource, Path]
) -> None:
    source, _root = big
    small = replace(big_config, workers=1, max_result_bytes=1_000_000)
    with QueryService(small) as service:
        with pytest.raises(QueryTooLargeError) as raised:
            service.submit(request(scan(source, "id", "value"))).table()
        assert raised.value.cause == "size"
        assert "larger than allowed" in explain(raised.value, "en")
        wait_until(lambda: service.idle_workers == 1)
        narrow = request(scan(source, "id"), window=Window(offset=0, limit=2))
        assert service.submit(narrow).table().num_rows == 2
