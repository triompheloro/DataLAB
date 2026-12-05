# SPDX-License-Identifier: AGPL-3.0-or-later
"""Errors of the query service, with the codes of data-queries.md, "Errors".

`cause` names why a query failed for the person reading: memory, spill (temporary disk space),
time, cancelled or worker_lost. `explain` gives the translated sentence naming the cause and the
action; it never contains a path, SQL or a value.
"""

from datalab_common import i18n
from datalab_common.errors import DataLabError


class QueryError(DataLabError):
    cause: str = "failed"


class QueryTimeoutError(QueryError):
    code, status = "query_timeout", 422
    cause = "time"


class QueryTooLargeError(QueryError):
    code, status = "query_too_large", 422

    def __init__(self, cause: str = "memory") -> None:
        super().__init__(f"query exceeded its {cause} allowance")
        self.cause = cause


class QueryCancelledError(QueryError):
    code, status = "query_cancelled", 409
    cause = "cancelled"

    def __init__(self, reason: str = "user") -> None:
        super().__init__("query cancelled")
        self.reason = reason


class TooManyQueriesError(QueryError):
    code, status = "too_many_queries", 429
    cause = "limit"


class QueryWorkerLostError(QueryError):
    code, status = "query_worker_lost", 503
    cause = "worker_lost"


def explain(error: QueryError, language: str) -> str:
    """The sentence shown to the person: the cause and what to do."""
    key = f"query.cause.{error.cause}"
    try:
        return i18n.message(language, key)
    except KeyError:
        return i18n.message(language, f"errors.{error.code}.detail")
