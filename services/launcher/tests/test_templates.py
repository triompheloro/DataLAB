# SPDX-License-Identifier: AGPL-3.0-or-later
"""The fixed container templates and the bounds on every input (T-LCH-01, T-LCH-03)."""

from typing import Any

import pytest
from datalab_launcher.settings import LauncherSettings
from datalab_launcher.templates import CreateRequest, RefusalError, build, network_name
from datalab_launcher.testing import BASE, OTHER, PARSER, request_body
from pydantic import ValidationError

SANDBOX = "0123456789abcdef0123456789abcdef"
TOKEN_VALUE = "placeholder"  # noqa: S105 - a test value
WITH_TOKEN = {"token": "abc"}


def spec(settings: LauncherSettings, **changes: Any) -> dict[str, Any]:
    return build(CreateRequest.model_validate(request_body(**changes)), SANDBOX, settings, 1000.0)


@pytest.mark.req("T-LCH-01")
@pytest.mark.req("NFR-SEC-020")
def test_a_task_sandbox_is_unprivileged_read_only_and_limited(settings: LauncherSettings) -> None:
    body = spec(settings)
    host = body["HostConfig"]
    assert body["User"] == "10001:10001"
    assert body["Image"] == BASE
    assert host["ReadonlyRootfs"] is True
    assert host["CapDrop"] == ["ALL"]
    assert "no-new-privileges:true" in host["SecurityOpt"]
    assert not host.get("Privileged")
    assert not host.get("Binds")
    assert not host.get("Devices")
    assert host["PidsLimit"] > 0
    assert host["Memory"] == host["MemorySwap"] > 0
    assert host["NetworkMode"] == f"datalab-sandbox-{SANDBOX}"
    assert host["Tmpfs"]["/scratch"].startswith("rw,noexec,nosuid,nodev,size=")
    assert host["Runtime"] == "runc"


@pytest.mark.req("NFR-SEC-020")
@pytest.mark.req("T-SBX-01")
@pytest.mark.parametrize("kind", ["task", "parser"])
def test_a_sandbox_has_no_shared_memory_outside_its_scratch_directory(
    settings: LauncherSettings, kind: str
) -> None:
    """The shared-memory directory is writable by any user and outside /scratch (#187 item 3; check
    2 of the escape suite): the sandbox has an IPC namespace of its own, with none mounted."""
    image = BASE if kind == "task" else PARSER
    host = spec(settings, kind=kind, image=image)["HostConfig"]
    assert host["IpcMode"] == "none"


@pytest.mark.req("NFR-SEC-020")
def test_the_gvisor_runtime_is_the_default() -> None:
    from datalab_common import config
    from datalab_launcher.testing import environment

    values = environment(DL_LAUNCHER_RUNTIME="gvisor")
    values.pop("DL_LAUNCHER_ALLOW_DEVELOPMENT")
    gvisor = config.load(LauncherSettings, values)
    assert spec(gvisor)["HostConfig"]["Runtime"] == "runsc"


@pytest.mark.req("T-LCH-01")
def test_a_container_is_labelled_for_accounting_and_reaping(settings: LauncherSettings) -> None:
    labels = spec(settings)["Labels"]
    assert labels["datalab.sandbox"] == SANDBOX
    assert labels["datalab.kind"] == "task"
    assert labels["datalab.workspace"] == "ws-1"
    assert labels["datalab.user"] == "user-1"
    assert labels["datalab.object"] == "notebook-1"
    assert 1000.0 < float(labels["datalab.expires"]) <= 1000.0 + 300


@pytest.mark.req("NFR-SEC-020")
def test_the_labels_carry_the_installation_and_each_sandbox_has_its_own_network(
    settings: LauncherSettings,
) -> None:
    body = spec(settings)
    assert body["Labels"]["datalab.installation"] == settings.installation
    other = spec(settings)
    assert body["HostConfig"]["NetworkMode"] == other["HostConfig"]["NetworkMode"]  # same id
    assert body["HostConfig"]["NetworkMode"] != "none"
    assert network_name(SANDBOX) == f"datalab-sandbox-{SANDBOX}"


@pytest.mark.req("NFR-SEC-021")
def test_the_token_is_the_only_secret_of_the_environment(settings: LauncherSettings) -> None:
    assert spec(settings)["Env"] == []
    body = spec(settings, **{"token": TOKEN_VALUE})
    # The credential, and the one address it is good for: the API service's sandbox listener,
    # reached under the alias it has on this sandbox's own network.
    assert body["Env"] == [
        "DL_SANDBOX_TOKEN=placeholder",
        f"DL_SANDBOX_URL=http://sandbox-api:{settings.listener_port}",
    ]
    assert "placeholder" not in str(body["Labels"])


@pytest.mark.req("T-LCH-01")
def test_a_parser_sandbox_has_no_network_and_no_token(settings: LauncherSettings) -> None:
    body = spec(settings, kind="parser", image=PARSER)
    assert body["HostConfig"]["NetworkMode"] == "none"
    with pytest.raises(RefusalError):
        spec(settings, kind="parser", image=PARSER, **WITH_TOKEN)


@pytest.mark.req("T-LCH-03")
@pytest.mark.parametrize(
    "changes",
    [
        {"image": OTHER},
        {"image": PARSER},  # the parser image for a task
        {"kind": "parser"},  # the task image for a parser
        {"image": "ubuntu:latest"},
    ],
)
def test_an_image_outside_the_registry_or_the_kind_is_refused(
    settings: LauncherSettings, changes: dict[str, Any]
) -> None:
    try:
        request = CreateRequest.model_validate(request_body(**changes))
    except ValidationError:
        return  # a reference that is not a digest never gets that far
    with pytest.raises(RefusalError):
        build(request, SANDBOX, settings, 0.0)


@pytest.mark.req("T-LCH-01")
@pytest.mark.parametrize(
    "changes",
    [
        {"kind": "kernel"},
        {"privileged": True},
        {"command": ["sh"]},
        {"mounts": ["/:/host"]},
        {"resources": {"memory_mb": 1_000_000}},
        {"resources": {"pids": 100_000}},
        {"resources": {"seconds": 86_400}},
        {"resources": {"memory_mb": 0}},
        {"resources": {"cpus": -1}},
        {"resources": {"runtime": "runc"}},
        {"workspace_id": "a b"},
        {"user_id": ""},
        {"object_id": "x" * 200},
        {"token": "not a token"},
        {"token": "a" * 5000},
    ],
)
def test_a_value_outside_the_template_is_refused(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        CreateRequest.model_validate(request_body(**changes))


@pytest.mark.req("T-LCH-01")
def test_smaller_resources_are_accepted(settings: LauncherSettings) -> None:
    body = spec(settings, resources={"memory_mb": 64, "pids": 16, "scratch_mb": 8, "seconds": 5})
    assert body["HostConfig"]["Memory"] == 64 * 1024 * 1024
    assert body["HostConfig"]["PidsLimit"] == 16
    assert 1000.0 < float(body["Labels"]["datalab.expires"]) <= 1005.0
