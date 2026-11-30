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
    assert "CMD [" in text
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


@pytest.mark.req("NFR-SEC-021")
def test_the_agent_asks_the_listener_for_its_context_with_its_token(tmp_path: Path) -> None:
    import http.server
    import json
    import subprocess
    import sys
    import threading

    seen: list[str] = []

    class Listener(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            seen.append(f"{self.path} {self.headers['Authorization']}")
            body = json.dumps({"sandbox_id": "s"}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            return

    server = http.server.HTTPServer(("127.0.0.1", 0), Listener)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        environment = {
            "DL_SANDBOX_TOKEN": "placeholder",
            "DL_SANDBOX_URL": f"http://127.0.0.1:{server.server_port}",
        }
        done = subprocess.run(  # noqa: S603 - the repository's own script, fixed arguments
            [sys.executable, "-I", str(ROOT / "images/sandbox-agent/agent.py")],
            capture_output=True,
            check=True,
            text=True,
            timeout=20,
            env=environment,
        )
        assert json.loads(done.stdout) == {"result": "pong", "context": {"sandbox_id": "s"}}
        assert seen == ["/sandbox/v1/context Bearer placeholder"]
        # An address nothing listens on: the task fails, and says nothing of the credential.
        failed = subprocess.run(  # noqa: S603
            [sys.executable, "-I", str(ROOT / "images/sandbox-agent/agent.py")],
            capture_output=True,
            check=False,
            text=True,
            timeout=20,
            env={**environment, "DL_SANDBOX_URL": "http://127.0.0.1:9"},
        )
        assert failed.returncode == 1
        assert "placeholder" not in failed.stdout + failed.stderr
    finally:
        server.shutdown()
