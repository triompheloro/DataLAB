# SPDX-License-Identifier: AGPL-3.0-or-later
"""The sync image and the test-only document kind (WP-M1-38; #158, decisions 18 and 20; NFR-SEC-032,
NFR-SEC-030, T-API-08).

The production builds of the API and sync images serve no document kind. The stack tests' install
passes the build argument that keeps `scratch`; nothing else does.
"""

import re
from pathlib import Path

import pytest
from datalab_common.testing_stack import TEST_KINDS, Stack

ROOT = Path(__file__).resolve().parents[2]
SYNC = (ROOT / "images/sync/Dockerfile").read_text(encoding="utf-8")
COMPOSE = (ROOT / "deploy/compose/compose.yaml").read_text(encoding="utf-8")


@pytest.mark.req("NFR-SEC-030")
def test_every_base_image_of_the_sync_image_is_pinned_by_digest() -> None:
    bases = re.findall(r"^FROM (\S+)", SYNC, re.MULTILINE)
    assert len(bases) == 2
    assert all(re.search(r"@sha256:[0-9a-f]{64}$", base) for base in bases), bases


@pytest.mark.req("NFR-SEC-032")
def test_the_sync_image_is_non_root_has_no_compiler_and_checks_its_kinds() -> None:
    final = SYNC.split("\nFROM ", 2)[2]
    assert "USER 10001:10001" in final
    assert "cargo" not in final.replace("--from=build", "")
    assert "HEALTHCHECK" in final
    # The build fails when the production build serves a kind, or the test build does not.
    assert "ARG DL_TEST_KINDS=off" in SYNC
    # The binary's own failure fails the build too: its output is taken in an assignment of `&&`.
    assert 'kinds="$(/src/target/release/dl-sync kinds)" \\\n    && if' in SYNC
    assert 'test -z "$kinds"' in SYNC
    assert "--features scratch" in SYNC


@pytest.mark.req("T-API-08")
def test_the_images_build_without_the_test_kind_unless_the_argument_says_so() -> None:
    # The API, the sync service and the gateway (which builds the web application and the
    # WebAssembly core), and no other, take the argument, `off` unless it is set.
    assert COMPOSE.count('args: { DL_TEST_KINDS: "${DL_TEST_KINDS:-off}" }') == 3
    gateway = (ROOT / "images/gateway/Dockerfile").read_text(encoding="utf-8")
    assert gateway.count("ARG DL_TEST_KINDS=off") == 2
    # The build fails when a default build holds the scratch editor or the scratch kind.
    assert "! grep -rq datalab-scratch-editor apps/web/dist" in gateway
    assert "! grep -q scratch /pkg/core_bg.wasm" in gateway
    # Only the stack tests' installs set it (their helper), and to the one test kind.
    assert TEST_KINDS == {"DL_TEST_KINDS": "scratch"}
    for path in (ROOT / "deploy").rglob("*"):
        if path.is_file() and path.suffix in {".py", ".yaml", ".sh", ".example"}:
            text = path.read_text(encoding="utf-8")
            if path.name != "compose.yaml":
                assert "DL_TEST_KINDS" not in text, path


@pytest.mark.req("T-API-08")
def test_the_test_stack_serves_the_test_kind_through_the_images_it_built(stack: Stack) -> None:
    kinds = stack.compose("exec", "-T", "sync", "/usr/local/bin/dl-sync", "kinds").stdout
    assert kinds.split() == ["scratch"]
    core = stack.compose(
        "exec", "-T", "api", "python", "-c", "import datalab_core;print(datalab_core.kinds())"
    )
    assert core.stdout.strip() == "['scratch']"


@pytest.mark.req("T-API-08")
@pytest.mark.parametrize(
    ("dockerfile", "command"),
    [
        ("images/sync/Dockerfile", ["/usr/local/bin/dl-sync", "kinds"]),
        (
            "images/api/Dockerfile",
            ["/app/.venv/bin/python", "-c", "import datalab_core;print(datalab_core.kinds())"],
        ),
    ],
)
def test_a_default_build_serves_no_kind(stack: Stack, dockerfile: str, command: list[str]) -> None:
    tag = f"datalab/kinds-check-{Path(dockerfile).parent.name}:default"
    # No build argument at all: what an operator's build, and `just build`, make.
    stack.docker("build", "--quiet", "--file", dockerfile, "--tag", tag, str(ROOT))
    try:
        shown = stack.docker("run", "--rm", "--entrypoint", command[0], tag, *command[1:]).stdout
    finally:
        stack.docker("image", "rm", "--force", tag, check=False)
    assert shown.strip() in {"", "[]"}


@pytest.mark.req("T-API-15")
def test_the_gateway_keeps_the_session_cookie_and_credentials_from_the_sync_service() -> None:
    caddyfile = (ROOT / "images/gateway/Caddyfile").read_text(encoding="utf-8")
    block = caddyfile.split("reverse_proxy https://sync:8081 {", 1)[1].split("transport http", 1)[0]
    assert "header_up -Cookie" in block
    assert "header_up -Authorization" in block
