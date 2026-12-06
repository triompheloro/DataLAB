# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Python step runner, run as a separate interpreter on prepared folders as the sandbox runs
it (WP-M2-09, acceptance criterion 5; FR-PREP-047): the body of `def transform(df, params):` gets
the input as a dataframe and the recipe's parameters, and what it returns is written as Parquet;
every failure is a report, with the line of the user's code, never a traceback with data in it.
The real sandbox is in test_code_python_sandbox.py."""

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pyarrow as pa  # type: ignore[import-untyped]  # pyarrow ships no type stubs
import pyarrow.parquet as pq  # type: ignore[import-untyped]  # pyarrow ships no type stubs
import pytest

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "images" / "sandbox-agent" / "step_runner.py"
AGENT = ROOT / "images" / "sandbox-agent" / "agent.py"


def run(
    folder: Path, code: str, params: dict[str, Any] | None = None, *, via_agent: bool = False
) -> tuple[dict[str, Any], pa.Table | None, subprocess.CompletedProcess[str]]:
    inputs, outputs = folder / "in", folder / "out"
    inputs.mkdir()
    outputs.mkdir()
    pq.write_table(
        pa.table({"id": [1, 2, 3], "label": ["a", "b", None], "value": [1.5, None, 3.0]}),
        inputs / "input.parquet",
    )
    (inputs / "code.py").write_text(code, encoding="utf-8")
    (inputs / "params.json").write_text(json.dumps(params or {}), encoding="utf-8")
    environment = {"DL_STEP_INPUT": str(inputs), "DL_STEP_OUTPUT": str(outputs)}
    if via_agent:
        environment["DL_TASK"] = "code_step"
    done = subprocess.run(  # noqa: S603 - the repository's own runner, fixed arguments
        [sys.executable, "-I", str(AGENT if via_agent else RUNNER)],
        env={**environment, "PATH": "/usr/bin"},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    report = json.loads((outputs / "report.json").read_text(encoding="utf-8"))
    result = outputs / "result.parquet"
    return report, pq.read_table(result) if result.exists() else None, done


@pytest.mark.req("FR-PREP-047")
def test_the_body_receives_the_dataframe_and_the_parameters_and_returns_one(tmp_path: Path) -> None:
    report, table, done = run(
        tmp_path,
        "df = df.copy()\ndf['double'] = df['id'] * params['factor']\nreturn df[df['id'] > 1]",
        {"factor": 2},
    )
    assert report == {"ok": True}
    assert done.returncode == 0
    assert table is not None
    assert table.column_names == ["id", "label", "value", "double"]
    assert table["id"].to_pylist() == [2, 3]
    assert table["double"].to_pylist() == [4, 6]
    assert table["label"].to_pylist() == ["b", None]


@pytest.mark.req("FR-PREP-047")
def test_the_agent_runs_the_step_when_the_template_selects_it(tmp_path: Path) -> None:
    report, table, _ = run(tmp_path, "return df", via_agent=True)
    assert report == {"ok": True}
    assert table is not None
    assert table.num_rows == 3


@pytest.mark.req("FR-PREP-047")
def test_the_code_may_be_indented_with_tabs_define_functions_and_import(tmp_path: Path) -> None:
    code = (
        "import math\ndef twice(x):\n\treturn x * 2\n\n"
        "if True:\n\tdf = df.assign(n=twice(df['id']))\nreturn df\n"
    )
    report, table, _ = run(tmp_path, code)
    assert report == {"ok": True}
    assert table is not None
    assert table["n"].to_pylist() == [2, 4, 6]


FAILURES: dict[str, tuple[str, dict[str, Any]]] = {
    "an exception": (
        "x = 1\ny = 1 / 0\nreturn df",
        {"ok": False, "code": "python_failed", "line": 2},
    ),
    "an unknown name": ("return undefined_name", {"ok": False, "code": "python_failed", "line": 1}),
    "a syntax error": ("x = (\nreturn df", {"ok": False, "code": "python_failed", "line": 1}),
    "a bad indent": ("if True:\nreturn df", {"ok": False, "code": "python_failed", "line": 2}),
    "a missing key": (
        "a = 1\nb = 2\nreturn df[['nope']]",
        {"ok": False, "code": "python_failed", "line": 3},
    ),
    "no return": ("df = df", {"ok": False, "code": "python_invalid_result"}),
    "a list": ("return [1, 2]", {"ok": False, "code": "python_invalid_result"}),
    "a series": ("return df['id']", {"ok": False, "code": "python_invalid_result"}),
    "a categorical of durations": (
        "import pandas as pd\n"
        "return pd.DataFrame({'c': pd.Categorical(pd.to_timedelta([1, 2, 1], unit='s'))})",
        {"ok": False, "code": "python_invalid_result"},
    ),
    "durations": (
        "import pandas as pd\nreturn pd.DataFrame({'c': pd.to_timedelta([1, 2], unit='s')})",
        {"ok": False, "code": "python_invalid_result"},
    ),
    "periods": (
        "import pandas as pd\n"
        "return pd.DataFrame({'c': pd.period_range('2024-01', periods=2, freq='M')})",
        {"ok": False, "code": "python_invalid_result"},
    ),
    "intervals": (
        "import pandas as pd\nreturn pd.DataFrame({'c': pd.interval_range(0, 2)})",
        {"ok": False, "code": "python_invalid_result"},
    ),
    "mixed objects": (
        "import pandas as pd\nreturn pd.DataFrame({'c': [1, 'a', 2.5]})",
        {"ok": False, "code": "python_invalid_result"},
    ),
    "lists": (
        "import pandas as pd\nreturn pd.DataFrame({'c': [[1], [2]]})",
        {"ok": False, "code": "python_invalid_result"},
    ),
    "an exit": ("import sys\nsys.exit(3)", {"ok": False, "code": "python_failed", "line": 2}),
    "an oversized message": (
        "raise ValueError('x' * 100000)",
        {"ok": False, "code": "python_failed", "line": 1},
    ),
}


@pytest.mark.req("FR-PREP-047")
@pytest.mark.parametrize("case", sorted(FAILURES))
def test_a_failure_is_a_report_with_the_line_of_the_code_and_no_result(
    tmp_path: Path, case: str
) -> None:
    code, expected = FAILURES[case]
    report, table, done = run(tmp_path, code)
    assert report == expected
    assert table is None
    # The traceback, which may hold values of the data, is not printed anywhere the caller reads.
    assert "Traceback" not in done.stdout
    assert "Traceback" not in done.stderr


@pytest.mark.req("FR-PREP-047")
def test_the_message_of_an_exception_is_never_in_the_report(tmp_path: Path) -> None:
    report, _, done = run(tmp_path, "raise ValueError('secret-value-from-the-data')")
    assert "secret-value-from-the-data" not in json.dumps(report)
    assert "secret-value-from-the-data" not in done.stdout + done.stderr


@pytest.mark.req("FR-PREP-047")
def test_a_missing_input_is_a_failed_step_not_a_crash(tmp_path: Path) -> None:
    outputs = tmp_path / "out"
    outputs.mkdir()
    done = subprocess.run(  # noqa: S603 - the repository's own runner, fixed arguments
        [sys.executable, "-I", str(RUNNER)],
        env={
            "DL_STEP_INPUT": str(tmp_path / "nothing"),
            "DL_STEP_OUTPUT": str(outputs),
            "PATH": "/usr/bin",
        },
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0
    assert json.loads((outputs / "report.json").read_text()) == {
        "ok": False,
        "code": "python_failed",
    }


ACCEPTED: dict[str, tuple[str, list[Any]]] = {
    "a categorical of strings": (
        "import pandas as pd\nreturn pd.DataFrame({'c': pd.Categorical(['a', 'b', 'a'])})",
        ["a", "b", "a"],
    ),
    "a categorical of floats": (
        "import pandas as pd\nreturn pd.DataFrame({'c': pd.Categorical([1.5, 2.5, 1.5])})",
        [1.5, 2.5, 1.5],
    ),
    "nullable integers": (
        "import pandas as pd\nreturn pd.DataFrame({'c': pd.array([1, None, 3], dtype='Int64')})",
        [1, None, 3],
    ),
    "decimals": (
        "import pandas as pd, decimal\n"
        "return pd.DataFrame({'c': [decimal.Decimal('1.5'), decimal.Decimal('2.25')]})",
        [__import__("decimal").Decimal("1.50"), __import__("decimal").Decimal("2.25")],
    ),
    "timestamps with a zone": (
        "import pandas as pd\n"
        "return pd.DataFrame({'c': pd.to_datetime(['2024-01-01 10:00'], utc=True)"
        ".tz_convert('Europe/Paris')})",
        [__import__("datetime").datetime(2024, 1, 1, 10, 0, tzinfo=__import__("datetime").UTC)],
    ),
}


@pytest.mark.req("FR-PREP-047")
@pytest.mark.parametrize("case", sorted(ACCEPTED))
def test_a_column_that_is_written_as_itself_is_accepted_with_its_values(
    tmp_path: Path, case: str
) -> None:
    code, expected = ACCEPTED[case]
    report, table, _ = run(tmp_path, code)
    assert report == {"ok": True}
    assert table is not None
    assert table["c"].to_pylist() == expected
