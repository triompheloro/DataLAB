# SPDX-License-Identifier: AGPL-3.0-or-later
"""The parser profile of the launcher (WP-M2-03; NFR-SEC-009, NFR-SEC-020, T-LCH-01, T-LCH-03): a
parser sandbox for one upload mounts, from the storage volume, only the folders prepared for it,
the raw file read-only, with no network, no token and no command."""

from typing import Any

import pytest
from datalab_common import config
from datalab_launcher.settings import LauncherSettings
from datalab_launcher.templates import CreateRequest, RefusalError, build
from datalab_launcher.testing import PARSER, environment, request_body
from pydantic import ValidationError

SANDBOX = "0123456789abcdef0123456789abcdef"
WORKSPACE = "01900000-0000-7000-8000-000000000001"
UPLOAD = "01900000-0000-7000-8000-000000000002"
JOB = '{"mode": "parse", "delimiter": ";"}'


@pytest.fixture
def storage() -> LauncherSettings:
    return config.load(LauncherSettings, environment(DL_LAUNCHER_STORAGE_VOLUME="datalab_storage"))


def parser(**changes: object) -> CreateRequest:
    body = request_body(
        kind="parser",
        image=PARSER,
        workspace_id=WORKSPACE,
        object_id=UPLOAD,
        sandbox_id=SANDBOX,
        job=JOB,
    )
    return CreateRequest.model_validate({**body, **changes})


@pytest.mark.req("NFR-SEC-009")
@pytest.mark.req("T-LCH-01")
def test_a_parser_sandbox_mounts_only_the_folders_of_its_upload(storage: LauncherSettings) -> None:
    body: dict[str, Any] = build(parser(), SANDBOX, storage, 1000.0)
    host = body["HostConfig"]
    folder = f"uploads/{WORKSPACE}/{UPLOAD}"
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
    assert host["NetworkMode"] == "none"
    assert host["ReadonlyRootfs"] is True
    assert host["CapDrop"] == ["ALL"]
    assert not host.get("Binds")
    assert "Cmd" not in body
    assert "Entrypoint" not in body


@pytest.mark.req("NFR-SEC-009")
def test_the_job_reaches_the_sandbox_in_its_environment_and_the_file_size_is_limited(
    storage: LauncherSettings,
) -> None:
    body: dict[str, Any] = build(parser(), SANDBOX, storage, 1000.0)
    assert f"DL_PARSE_JOB={JOB}" in body["Env"]
    assert not [item for item in body["Env"] if "TOKEN" in item]
    names = {item["Name"]: item["Hard"] for item in body["HostConfig"]["Ulimits"]}
    assert names["fsize"] > 2 * 1024**3
    assert names["nofile"] == 256


@pytest.mark.req("T-LCH-03")
def test_a_parser_job_is_refused_without_the_storage_volume_of_the_installation() -> None:
    nothing = config.load(LauncherSettings, environment())
    with pytest.raises(RefusalError):
        build(parser(), SANDBOX, nothing, 1000.0)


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
def test_a_folder_is_built_only_from_identifiers_never_from_a_path(
    storage: LauncherSettings, changes: dict[str, object]
) -> None:
    with pytest.raises((RefusalError, ValidationError)):
        build(parser(**changes), SANDBOX, storage, 1000.0)


@pytest.mark.req("T-LCH-03")
def test_only_a_parser_takes_a_job_and_a_job_is_a_json_object(storage: LauncherSettings) -> None:
    with pytest.raises(RefusalError):
        build(
            CreateRequest.model_validate(request_body(job=JOB, sandbox_id=SANDBOX)),
            SANDBOX,
            storage,
            1000.0,
        )
    for job in ("nope", "[1]", '"x"', "x" * 20000):
        with pytest.raises(ValidationError):
            parser(job=job)
    with pytest.raises(ValidationError):
        CreateRequest.model_validate(request_body(kind="parser", image=PARSER, mounts=["/"]))


@pytest.mark.req("T-LCH-03")
def test_a_parser_with_a_token_is_still_refused(storage: LauncherSettings) -> None:
    with pytest.raises(RefusalError):
        build(parser(token="abc"), SANDBOX, storage, 1000.0)  # noqa: S106 - a test value


@pytest.mark.req("T-LCH-03")
def test_the_storage_volume_setting_is_a_name_not_a_path() -> None:
    with pytest.raises(config.ConfigurationError, match="DL_LAUNCHER_STORAGE_VOLUME"):
        config.load(LauncherSettings, environment(DL_LAUNCHER_STORAGE_VOLUME="/var/lib/docker"))
