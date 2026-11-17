# SPDX-License-Identifier: AGPL-3.0-or-later
import logging

import pytest
from datalab_common import correlation, logs
from datalab_common.testing import CapturedLogs, capture_logs

log = logs.get_logger("datalab_common.tests")
PLANTED = "Planted-7731"


@pytest.mark.req("NFR-OPS-004")
def test_a_line_is_json_with_the_fixed_fields_in_order(captured: CapturedLogs) -> None:
    log.info("storage.written", "File stored", size_bytes=10)
    (line,) = captured.lines()
    assert list(line)[:7] == list(logs.FIXED)
    assert line == {
        "time": "2026-11-17T09:30:00.000Z",
        "level": "info",
        "service": "test",
        "event": "storage.written",
        "correlation_id": None,
        "user_id": None,
        "message": "File stored",
        "size_bytes": 10,
    }


@pytest.mark.req("NFR-OPS-005")
def test_a_line_carries_the_current_correlation_identifier(captured: CapturedLogs) -> None:
    identifier = correlation.new()
    with correlation.bound(identifier):
        log.warning("job.retried", "Retrying")
    assert captured.lines()[0]["correlation_id"] == identifier


@pytest.mark.req("NFR-OPS-004")
@pytest.mark.parametrize(
    "name",
    [
        "password",
        "client_secret",
        "accessToken",
        "Authorization",
        "set_cookie",
        "api_key",
        "private_key",
        "sql",
        "cell_value",
        "rows",
        "query_results",
        "file_content",
        "body",
        "sql_text",
        "query",
        "query_text",
        "statement",
        "params",
        "parameters",
    ],
)
def test_a_forbidden_field_name_is_replaced_by_the_marker(
    captured: CapturedLogs, name: str
) -> None:
    log.info("test.event", "Event", **{name: PLANTED})
    assert captured.lines()[0][name] == logs.REDACTED
    assert PLANTED not in captured.raw()[0]


@pytest.mark.req("NFR-OPS-004")
def test_forbidden_names_are_redacted_at_any_depth(captured: CapturedLogs) -> None:
    log.info("test.event", "Event", request={"headers": [{"cookie": PLANTED}], "token": PLANTED})
    assert captured.lines()[0]["request"] == {
        "headers": [{"cookie": logs.REDACTED}],
        "token": logs.REDACTED,
    }


@pytest.mark.parametrize("name", ["row_count", "sql_hash", "duration_ms", "route", "status"])
def test_counts_and_hashes_of_data_can_be_logged(captured: CapturedLogs, name: str) -> None:
    log.info("test.event", "Event", **{name: 3})
    assert captured.lines()[0][name] == 3


def test_a_field_cannot_overwrite_a_fixed_field(captured: CapturedLogs) -> None:
    log.info("test.event", "Event", service="other", level="error")
    line = captured.lines()[0]
    assert (line["service"], line["level"]) == ("test", "info")


def test_an_exception_is_logged_without_its_message(captured: CapturedLogs) -> None:
    try:
        raise KeyError(PLANTED)
    except KeyError as error:
        log.error("test.failed", "Failed", error=error)
    line = captured.lines()[0]
    assert line["exception_type"] == "builtins.KeyError"
    frames = line["frames"]
    assert isinstance(frames, list)
    assert any("test_logs.py" in frame for frame in frames)
    assert PLANTED not in captured.raw()[0]


def test_library_records_use_the_same_format(captured: CapturedLogs) -> None:
    logging.getLogger("uvicorn.error").info("Started server process")
    line = captured.lines()[0]
    assert (line["event"], line["message"]) == ("log.record", "Started server process")


def test_levels_below_the_configured_one_are_not_written() -> None:
    with capture_logs("test", "warning") as captured:
        log.info("test.event", "Hidden")
        log.debug("test.event", "Hidden")
        log.warning("test.event", "Shown")
    assert [line["message"] for line in captured.lines()] == ["Shown"]


def test_an_event_name_must_be_dotted_lower_case(captured: CapturedLogs) -> None:
    with pytest.raises(ValueError, match="dotted"):
        log.info("NotDotted", "Event")


@pytest.mark.parametrize("name", ["", "__", "-"])
def test_a_name_without_words_is_not_forbidden(name: str) -> None:
    assert not logs.forbidden(name)
