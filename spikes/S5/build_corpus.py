# SPDX-License-Identifier: AGPL-3.0-or-later
"""Writes corpus/<type>.jsonl from corpus_src/. The jsonl files are committed; --check compares."""

import sys
from pathlib import Path

from corpus_src import filter as c_filter
from corpus_src import group, impute, join, pivot, train
from corpus_src.base import dumps

HERE = Path(__file__).parent
MODULES = {
    "rows.filter": c_filter,
    "reshape.group": group,
    "combine.join": join,
    "reshape.pivot": pivot,
    "ml.impute": impute,
    "ml.train": train,
}


def render() -> dict[str, str]:
    return {
        name: "".join(dumps(case) + "\n" for case in module.build())
        for name, module in MODULES.items()
    }


def main() -> int:
    out = HERE / "corpus"
    out.mkdir(exist_ok=True)
    status = 0
    for name, text in render().items():
        path = out / f"{name}.jsonl"
        if "--check" in sys.argv:
            if not path.exists() or path.read_text() != text:
                print(f"{path} differs from corpus_src")
                status = 1
        else:
            path.write_text(text)
    return status


if __name__ == "__main__":
    sys.exit(main())
