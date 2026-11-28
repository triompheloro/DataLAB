# SPDX-License-Identifier: AGPL-3.0-or-later
"""The test-only `scratch` editor is in no build but a test build (WP-M1-39, acceptance
criterion 7; #158, decision 20), and a test build loads the document core's WebAssembly file."""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MARKER = "datalab-scratch-editor"


def build(folder: Path, test_kinds: str | None) -> Path:
    """The web application built as the images build it, with `DL_TEST_KINDS` when given."""
    environment = {key: value for key, value in os.environ.items() if key != "DL_TEST_KINDS"}
    if test_kinds is not None:
        environment["DL_TEST_KINDS"] = test_kinds
    pnpm = shutil.which("pnpm")
    assert pnpm is not None
    done = subprocess.run(  # noqa: S603 - pnpm with fixed arguments
        [pnpm, "--filter", "@datalab/web", "exec", "vite", "build", "--outDir", str(folder)],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    return folder


def files(folder: Path, suffixes: tuple[str, ...]) -> list[Path]:
    return [path for path in folder.rglob("*") if path.suffix in suffixes]


def text_of(folder: Path) -> str:
    return "".join(path.read_text(encoding="utf-8") for path in files(folder, (".js", ".css")))


@pytest.mark.parametrize("test_kinds", [None, "off"])
def test_a_production_build_holds_no_scratch_editor(
    tmp_path: Path, test_kinds: str | None
) -> None:
    built = build(tmp_path / "dist", test_kinds)
    assert MARKER not in text_of(built)
    assert not [path for path in built.rglob("*") if "ScratchEditor" in path.name]


def test_a_test_build_holds_the_scratch_editor_and_loads_the_core(tmp_path: Path) -> None:
    built = build(tmp_path / "dist", "scratch")
    assert MARKER in text_of(built)
    wasm = files(built, (".wasm",))
    assert len(wasm) == 1
    # The editor's code names the emitted file, so that the page fetches it from its own origin.
    assert re.search(re.escape(wasm[0].name), text_of(built))
