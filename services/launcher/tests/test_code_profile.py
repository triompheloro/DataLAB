# SPDX-License-Identifier: AGPL-3.0-or-later
"""The code step profile of the launcher (WP-M2-09; FR-PREP-047, NFR-SEC-020, T-LCH-01, T-LCH-03):
a Python step runs in a sandbox of the base image that mounts, from the storage volume, only the
two folders prepared for it, the input read-only, with no network and no token."""

from typing import Any

import pytest
from datalab_common import config
from datalab_launcher.settings import LauncherSettings
from datalab_launcher.templates import CreateRequest, RefusalError, build
from datalab_launcher.testing import BASE, PARSER, environment, request_body
from pydantic import ValidationError

SANDBOX = "0123456789abcdef0123456789abcdef"
WORKSPACE = "01900000-0000-7000-8000-000000000001"
RECIPE = "01900000-0000-7000-8000-000000000003"


@pytest.fixture
def storage() -> LauncherSettings:
    return config.load(LauncherSettings, environment(DL_LAUNCHER_STORAGE_VOLUME="datalab_storage"))


def code(**changes: object) -> CreateRequest:
    body = request_body(
        kind="code", image=BASE, workspace_id=WORKSPACE, object_id=RECIPE, sandbox_id=SANDBOX
    )
    return CreateRequest.model_validate({**body, **changes})


@pytest.mark.req("FR-PREP-047")
@pytest.mark.req("T-LCH-01")
def test_a_code_sandbox_mounts_only_the_two_folders_of_its_run(storage: LauncherSettings) -> None:
    body: dict[str, Any] = build(code(), SANDBOX, storage, 1000.0)
    host = body["HostConfig"]
    folder = f"code/{WORKSPACE}/{RECIPE}"
    assert host["Mounts"] == [
        {
            "Type": "volume",
            "Source": "datalab_storage",
            "Target": "/input",
            "ReadOnly": True,
            "VolumeOptions": {"NoCopy": True, "Subpath": f"{folder}/in-{SANDBOX}"},
        },
        {
            "Type": "volume",
            "Source": "datalab_storage",
            "Target": "/output",
            "ReadOnly": False,
            "VolumeOptions": {"NoCopy": True, "Subpath": f"{folder}/out-{SANDBOX}"},
        },
    ]
    assert host["NetworkMode"] == "none"  # no network and so no listener call
    assert host["ReadonlyRootfs"] is True
    assert host["CapDrop"] == ["ALL"]
    assert not host.get("Binds")
    assert "Cmd" not in body
    assert "Entrypoint" not in body


@pytest.mark.req("FR-PREP-047")
def test_a_code_sandbox_runs_the_base_image_with_the_step_runner_selected_and_no_credential(
    storage: LauncherSettings,
) -> None:
    body: dict[str, Any] = build(code(), SANDBOX, storage, 1000.0)
    assert body["Image"] == BASE
    assert "DL_TASK=code_step" in body["Env"]
    assert not [item for item in body["Env"] if "TOKEN" in item or "URL" in item]
    names = {item["Name"]: item["Hard"] for item in body["HostConfig"]["Ulimits"]}
    assert names["fsize"] > 2 * 1024**3
    assert body["Labels"]["datalab.kind"] == "code"


@pytest.mark.req("T-LCH-03")
def test_a_code_sandbox_is_refused_a_token_a_job_the_parser_image_or_no_storage(
    storage: LauncherSettings,
) -> None:
    with pytest.raises(RefusalError):
        build(code(token="abc"), SANDBOX, storage, 1000.0)  # noqa: S106 - a test value
    with pytest.raises(RefusalError):
        build(code(job='{"mode": "parse"}'), SANDBOX, storage, 1000.0)
    with pytest.raises(RefusalError):
        build(code(image=PARSER), SANDBOX, storage, 1000.0)
    with pytest.raises(RefusalError):
        build(code(), SANDBOX, config.load(LauncherSettings, environment()), 1000.0)


@pytest.mark.req("T-LCH-03")
@pytest.mark.parametrize(
    "changes",
    [
        {"workspace_id": "../other"},
        {"object_id": "ws/../../x"},
        {"object_id": "UPPER-CASE-NOT-A-UUID"},
        {"sandbox_id": None},
    ],
)
def test_the_folders_are_built_only_from_identifiers(
    storage: LauncherSettings, changes: dict[str, object]
) -> None:
    with pytest.raises((RefusalError, ValidationError)):
        build(code(**changes), SANDBOX, storage, 1000.0)
