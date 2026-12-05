# SPDX-License-Identifier: AGPL-3.0-or-later
"""The executor: a pool of DuckDB workers behind admission control (query-engine.md)."""

from datalab_query.executor.service import ExecutorConfig, QueryHandle, QueryService

__all__ = ["ExecutorConfig", "QueryHandle", "QueryService"]
