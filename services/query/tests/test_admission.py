# SPDX-License-Identifier: AGPL-3.0-or-later
"""Admission control without processes: who starts first, and who is refused."""

import uuid

import pytest
from datalab_query.executor.admission import Admission, Ticket
from datalab_query.executor.errors import TooManyQueriesError

ALICE, BOB = uuid.uuid4(), uuid.uuid4()


def ticket(name: str, user: uuid.UUID = ALICE, priority: str = "interactive") -> Ticket:
    return Ticket(query_id=name, user_id=user, priority=priority)  # type: ignore[arg-type]


def names(units: list[list[Ticket]]) -> list[list[str]]:
    return [[item.query_id for item in unit] for unit in units]


@pytest.mark.req("NFR-PERF-013")
def test_an_interactive_query_is_admitted_before_a_queued_refresh_and_export() -> None:
    admission = Admission(pool_size=1, per_user_limit=4, queue_limit=64)
    admission.enter([ticket("refresh", BOB, "refresh")])
    admission.enter([ticket("export", BOB, "export")])
    admission.enter([ticket("page", ALICE)])
    assert names(admission.admit(free=1)) == [["page"]]
    admission.leave("page")
    assert names(admission.admit(free=1)) == [["refresh"]]
    admission.leave("refresh")
    assert names(admission.admit(free=1)) == [["export"]]


@pytest.mark.req("NFR-PERF-013")
def test_background_work_waits_while_an_interactive_group_waits_for_workers() -> None:
    admission = Admission(pool_size=3, per_user_limit=4, queue_limit=64)
    admission.enter([ticket("a"), ticket("b"), ticket("c")])
    admission.enter([ticket("refresh", BOB, "refresh")])
    assert admission.admit(free=2) == []
    assert names(admission.admit(free=3)) == [["a", "b", "c"]]


@pytest.mark.req("NFR-PERF-013")
def test_the_queries_of_one_group_are_admitted_together() -> None:
    admission = Admission(pool_size=4, per_user_limit=4, queue_limit=64)
    admission.enter([ticket("v1"), ticket("v2"), ticket("v3")])
    assert admission.admit(free=2) == []
    assert names(admission.admit(free=4)) == [["v1", "v2", "v3"]]


@pytest.mark.req("NFR-PERF-013")
def test_a_group_larger_than_the_pool_runs_in_pool_sized_parts() -> None:
    admission = Admission(pool_size=2, per_user_limit=4, queue_limit=64)
    admission.enter([ticket("v1"), ticket("v2"), ticket("v3")])
    assert names(admission.admit(free=2)) == [["v1", "v2"]]
    assert admission.admit(free=0) == []  # the rest waits for a worker
    assert names(admission.admit(free=1)) == [["v3"]]


@pytest.mark.req("NFR-PERF-013")
def test_one_user_cannot_run_more_than_the_limit_and_others_are_served() -> None:
    admission = Admission(pool_size=4, per_user_limit=3, queue_limit=64)
    admission.enter([ticket(f"q{i}") for i in range(5)])
    admission.enter([ticket("bob", BOB)])
    started = [unit for unit in admission.admit(free=4)]
    assert sorted(item.query_id for unit in started for item in unit) == ["bob", "q0", "q1", "q2"]
    assert admission.admit(free=4) == []  # alice is at her limit of running queries
    admission.leave("q0")
    assert names(admission.admit(free=4)) == [["q3"]]


@pytest.mark.req("NFR-PERF-013")
def test_a_user_at_the_running_limit_does_not_block_others_behind() -> None:
    admission = Admission(pool_size=4, per_user_limit=1, queue_limit=64)
    admission.enter([ticket("a1")])
    admission.admit(free=4)
    admission.enter([ticket("a2")])
    admission.enter([ticket("b1", BOB)])
    assert names(admission.admit(free=3)) == [["b1"]]


@pytest.mark.req("NFR-PERF-013")
def test_queued_queries_are_capped_apart_from_running_ones() -> None:
    admission = Admission(pool_size=1, per_user_limit=1, queue_limit=2)
    admission.enter([ticket("run")])
    admission.admit(free=1)  # running queries do not count against the queue cap
    admission.enter([ticket("w1"), ticket("w2")])
    with pytest.raises(TooManyQueriesError):
        admission.enter([ticket("w3")])
    admission.enter([ticket("bob", BOB)])


@pytest.mark.req("NFR-PERF-013")
def test_a_group_larger_than_the_limit_runs_in_parts_and_is_refused_only_over_the_queue_cap() -> (
    None
):
    admission = Admission(pool_size=4, per_user_limit=2, queue_limit=5)
    admission.enter([ticket(f"v{i}") for i in range(5)])
    assert names(admission.admit(free=4)) == [["v0", "v1"]]
    admission.leave("v0")
    admission.leave("v1")
    assert names(admission.admit(free=4)) == [["v2", "v3"]]
    with pytest.raises(TooManyQueriesError):
        admission.enter([ticket(f"w{i}") for i in range(6)])
    assert admission.admit(free=4) == []


@pytest.mark.req("NFR-PERF-013")
def test_a_cancelled_queued_query_leaves_the_queue_and_frees_its_queue_slot() -> None:
    admission = Admission(pool_size=1, per_user_limit=1, queue_limit=1)
    admission.enter([ticket("queued")])
    assert admission.withdraw("queued") is True
    admission.enter([ticket("next")])
    assert names(admission.admit(free=1)) == [["next"]]
    assert admission.withdraw("next") is False  # already admitted
