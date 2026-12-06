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
        result.to_parquet(output / "result.parquet", engine="pyarrow", index=False)
    except Exception:
        return _report(output, {"ok": False, "code": "python_invalid_result"})
    return _report(output, {"ok": True})


if __name__ == "__main__":
    sys.exit(main())
