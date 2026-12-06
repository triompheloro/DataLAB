# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Python step runner (WP-M2-09; FR-PREP-047): runs the body of `def transform(df, params):`
on the dataframe in `/input/input.parquet`, with the recipe's parameters of `/input/params.json`,
and writes the returned dataframe to `/output/result.parquet` and a report to
`/output/report.json`: `{"ok": true}` or `{"ok": false, "code": ..., "line": n}`.

The report never holds the message or the traceback of the code, which may quote the data: only
a code and the line of the user's code. It runs in a sandbox with no network; the folders are
those the launcher mounted (`DL_STEP_INPUT` and `DL_STEP_OUTPUT` change them for tests)."""

import json
import os
import sys
import textwrap
import traceback
from pathlib import Path
from typing import Any

FILENAME = "<step>"


def _report(output: Path, body: dict[str, Any]) -> int:
    (output / "report.json").write_text(json.dumps(body), encoding="utf-8")
    return 0


def _line(error: BaseException) -> int | None:
    """The line of the user's body where the error is: the wrapper adds one line above it."""
    if isinstance(error, SyntaxError) and error.filename == FILENAME and error.lineno:
        return max(error.lineno - 1, 1)
    lines = [f.lineno for f in traceback.extract_tb(error.__traceback__) if f.filename == FILENAME]
    return max(lines[-1] - 1, 1) if lines and lines[-1] else None


def _flat(kind: Any, pa: Any) -> bool:
    """A column type the query service reads with the values that were written (the same rule as
    its own check): no nested type, no duration, decimals up to 38 digits, times in
    microseconds or coarser."""
    if pa.types.is_dictionary(kind):
        return _flat(kind.value_type, pa)
    if pa.types.is_decimal(kind):
        return bool(pa.types.is_decimal128(kind))
    if pa.types.is_time64(kind):
        return str(kind.unit) == "us"
    checks = (
        pa.types.is_boolean, pa.types.is_integer, pa.types.is_floating, pa.types.is_string,
        pa.types.is_large_string, pa.types.is_date, pa.types.is_timestamp, pa.types.is_time32,
        pa.types.is_null,
    )  # fmt: skip
    return any(check(kind) for check in checks)


def _table(result: Any, pandas: Any) -> Any:
    """The dataframe as an Arrow table with plain columns. A categorical column is decoded to the
    type of its categories first: Parquet would keep only its integer codes for some types
    (a categorical of durations). Anything that cannot be written as itself is refused."""
    import pyarrow

    for name in result.columns:
        if isinstance(result[name].dtype, pandas.CategoricalDtype):
            result[name] = result[name].astype(result[name].cat.categories.dtype)
    table = pyarrow.Table.from_pandas(result, preserve_index=False)
    if not all(_flat(field.type, pyarrow) for field in table.schema):
        raise TypeError("a column of a type that is not written as itself")
    return table


def main() -> int:
    inputs = Path(os.environ.get("DL_STEP_INPUT", "/input"))
    output = Path(os.environ.get("DL_STEP_OUTPUT", "/output"))
    failed: dict[str, Any] = {"ok": False, "code": "python_failed"}
    try:
        import pandas

        frame = pandas.read_parquet(inputs / "input.parquet", engine="pyarrow")
        code = (inputs / "code.py").read_text(encoding="utf-8")
        params = json.loads((inputs / "params.json").read_text(encoding="utf-8"))
    except Exception:
        return _report(output, failed)
    source = "def transform(df, params):\n" + textwrap.indent(code, "    ") + "\n"
    scope: dict[str, Any] = {}
    try:
        exec(compile(source, FILENAME, "exec"), scope)  # noqa: S102 - user code, in the sandbox
        result = scope["transform"](frame, params)
    except BaseException as error:
        line = _line(error)
        return _report(output, {**failed, **({"line": line} if line else {})})
    if not isinstance(result, pandas.DataFrame):
        return _report(output, {"ok": False, "code": "python_invalid_result"})
    try:
        import pyarrow.parquet

        pyarrow.parquet.write_table(_table(result, pandas), output / "result.parquet")
    except Exception:
        return _report(output, {"ok": False, "code": "python_invalid_result"})
    return _report(output, {"ok": True})


if __name__ == "__main__":
    sys.exit(main())
