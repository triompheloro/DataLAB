# SPDX-License-Identifier: AGPL-3.0-or-later
"""The sandbox images (WP-M1-23; NFR-SEC-032, NFR-SEC-030, T-SBX-01)."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
NAMES = ("sandbox-base", "sandbox-parser", "launcher")


def dockerfile(name: str) -> str:
    return (ROOT / "images" / name / "Dockerfile").read_text(encoding="utf-8")


@pytest.mark.req("NFR-SEC-030")
@pytest.mark.parametrize("name", NAMES)
def test_every_base_image_is_pinned_by_digest(name: str) -> None:
    bases = re.findall(r"^FROM (\S+)", dockerfile(name), re.MULTILINE)
    assert bases
    assert all(re.search(r"@sha256:[0-9a-f]{64}$", base) for base in bases), bases


@pytest.mark.req("NFR-SEC-032")
@pytest.mark.parametrize("name", NAMES)
def test_every_image_runs_as_a_non_root_user(name: str) -> None:
    last = dockerfile(name).rsplit("\nFROM ", 1)[-1]
    assert re.search(r"^USER 10001:10001$", last, re.MULTILINE)


@pytest.mark.req("NFR-SEC-032")
@pytest.mark.parametrize("name", ("sandbox-base", "sandbox-parser"))
def test_a_sandbox_image_holds_no_compiler_secret_or_shell_entrypoint(name: str) -> None:
    text = dockerfile(name)
    assert "gcc" not in text
    assert "ENTRYPOINT [" in text
    assert not re.search(r"^(ENV|ARG)\s+\S*(SECRET|PASSWORD|TOKEN)", text, re.MULTILINE | re.I)


@pytest.mark.req("NFR-SEC-032")
def test_the_agent_skeleton_runs_one_built_in_task_and_prints_its_result() -> None:
    import json
    import subprocess
    import sys

    done = subprocess.run(  # noqa: S603 - the repository's own script, fixed arguments
        [sys.executable, "-I", str(ROOT / "images/sandbox-agent/agent.py")],
        capture_output=True,
        check=True,
        text=True,
        timeout=20,
    )
    assert json.loads(done.stdout) == {"result": "pong"}
