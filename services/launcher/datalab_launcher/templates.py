# SPDX-License-Identifier: AGPL-3.0-or-later
"""The fixed container template of each sandbox kind (sandbox.md, "Isolation"; T-LCH-01, T-LCH-03).

A request carries identifiers and numbers, every one validated and bounded, and an image that must
be one of the installation's own, by digest. Nothing else reaches the container's configuration:
there is no command, mount, device, capability or runtime option in a request.
"""

import json
import re
from typing import Any, Final, Literal

from datalab_common.errors import FieldProblem, ValidationFailedError
from pydantic import BaseModel, ConfigDict, Field, field_validator

from datalab_launcher.settings import DIGEST, LauncherSettings

LABEL: Final = "datalab.sandbox"
INSTALLATION: Final = "datalab.installation"
PREFIX: Final = "datalab-sandbox-"
# The name under which the API service is reachable on a sandbox's own network.
API_ALIAS: Final = "sandbox-api"
# Anchored: a pattern of Pydantic matches anywhere in the value otherwise.
IDENTIFIER: Final = r"^[A-Za-z0-9._:-]{1,64}$"
TOKEN: Final = r"^[A-Za-z0-9._~+/=-]{1,2048}$"  # noqa: S105 - a pattern, not a secret
USER: Final = "10001:10001"
MIB: Final = 1024 * 1024
# The image role each kind runs.
ROLE: Final = {"task": "base", "parser": "parser", "code": "base"}
# The fixed default limits are also the upper bounds (quotas come with WP-M7-12).
MEMORY_MB: Final = 512
PIDS: Final = 128
SCRATCH_MB: Final = 256
SECONDS: Final = 300
FILES: Final = 256
# The parser profile (WP-M2-03): one upload's raw file mounted read-only at /input, one folder of
# its own mounted at /output, for the Parquet file and the report; the job (the user's overrides)
# arrives in the environment. No file the parser writes is larger than FSIZE_BYTES.
UUID: Final = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
JOB_CHARACTERS: Final = 16384
FSIZE_BYTES: Final = 2048 * MIB + 64 * MIB
INPUT: Final = "/input"
OUTPUT: Final = "/output"


class RefusalError(ValidationFailedError):
    """A value outside the template's bounds."""

    def __init__(self, field_name: str) -> None:
        super().__init__(
            problems=(FieldProblem(f"/{field_name}", "invalid_value", "invalid_value"),)
        )


class Resources(BaseModel):
    model_config = ConfigDict(extra="forbid")

    memory_mb: int = Field(default=MEMORY_MB, ge=16, le=MEMORY_MB)
    cpus: float = Field(default=1.0, gt=0, le=1.0)
    pids: int = Field(default=PIDS, ge=1, le=PIDS)
    scratch_mb: int = Field(default=SCRATCH_MB, ge=1, le=SCRATCH_MB)
    seconds: int = Field(default=SECONDS, ge=1, le=SECONDS)


class CreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    kind: Literal["task", "parser", "code"]
    image: str = Field(pattern=f"^{DIGEST.pattern}$")
    workspace_id: str = Field(pattern=IDENTIFIER)
    user_id: str = Field(pattern=IDENTIFIER)
    object_id: str = Field(pattern=IDENTIFIER)
    resources: Resources = Field(default_factory=lambda: Resources())
    token: str | None = Field(default=None, pattern=TOKEN, repr=False)
    # Chosen by the caller, so that the token it issues can name the sandbox it is for.
    sandbox_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    # A parser sandbox's job: a JSON object, the mode and the user's overrides (parser profile).
    job: str | None = Field(default=None, max_length=JOB_CHARACTERS, repr=False)

    @field_validator("job")
    @classmethod
    def _job_is_an_object(cls, value: str | None) -> str | None:
        if value is not None:
            try:
                found = json.loads(value)
            except ValueError:
                raise ValueError("a job is JSON") from None
            if not isinstance(found, dict):
                raise ValueError("a job is a JSON object")
        return value


def network_name(sandbox_id: str) -> str:
    """The sandbox's own network, named like its container."""
    return PREFIX + sandbox_id


def build(
    request: CreateRequest, sandbox_id: str, settings: LauncherSettings, now: float
) -> dict[str, object]:
    """The container's configuration for `request`, started at `now` (epoch seconds)."""
    if dict(settings.images).get(ROLE[request.kind]) != request.image:
        raise RefusalError("image")
    # A parser reads one file and a Python step one input, both with no network: no credential.
    if request.kind in ("parser", "code") and request.token is not None:
        raise RefusalError("token")
    if request.kind == "code" and request.job is not None:
        raise RefusalError("job")
    limits = request.resources
    environment = (
        []
        if request.token is None
        else [
            f"DL_SANDBOX_TOKEN={request.token}",
            f"DL_SANDBOX_URL=http://{API_ALIAS}:{settings.listener_port}",
        ]
    )
    mounts: list[dict[str, object]] = []
    ulimits = [{"Name": "nofile", "Soft": FILES, "Hard": FILES}]
    if request.job is not None or request.kind == "code":
        mounts = parser_mounts(request, sandbox_id, settings)
        environment += (
            [f"DL_PARSE_JOB={request.job}"] if request.kind == "parser" else ["DL_TASK=code_step"]
        )
        environment.append("TMPDIR=/scratch")
        ulimits.append({"Name": "fsize", "Soft": FSIZE_BYTES, "Hard": FSIZE_BYTES})
    spec: dict[str, Any] = {
        "Image": request.image,
        "User": USER,
        "Env": environment,
        "Labels": {
            LABEL: sandbox_id,
            INSTALLATION: settings.installation,
            "datalab.kind": request.kind,
            "datalab.workspace": request.workspace_id,
            "datalab.user": request.user_id,
            "datalab.object": request.object_id,
            "datalab.expires": str(now + limits.seconds),
        },
        "StopTimeout": 2,
        "HostConfig": {
            "Runtime": "runsc" if settings.runtime == "gvisor" else "runc",
            "ReadonlyRootfs": True,
            # No /dev/shm: it is writable by any user and outside the scratch volume (#187 item
            # 3), and a shared IPC namespace would reach other containers' memory.
            "IpcMode": "none",
            "CapDrop": ["ALL"],
            "SecurityOpt": ["no-new-privileges:true"],
            "NetworkMode": network_name(sandbox_id) if request.kind == "task" else "none",
            "Memory": limits.memory_mb * MIB,
            "MemorySwap": limits.memory_mb * MIB,
            "NanoCpus": int(limits.cpus * 1_000_000_000),
            "PidsLimit": limits.pids,
            "Ulimits": ulimits,
            "Tmpfs": {
                "/scratch": f"rw,noexec,nosuid,nodev,size={limits.scratch_mb}m,uid=10001,"
                "gid=10001,mode=0700"
            },
            "RestartPolicy": {"Name": "no"},
        },
    }
    if mounts:
        spec["HostConfig"]["Mounts"] = mounts
    return spec


def parser_mounts(
    request: CreateRequest, sandbox_id: str, settings: LauncherSettings
) -> list[dict[str, object]]:
    """The two mounts of a parser sandbox: of the storage volume, only the folders of one upload
    that the caller prepared, built from validated identifiers and never from a path: the raw file
    (read-only) and the folder for the results."""
    if request.kind not in ("parser", "code") or not settings.storage_volume:
        raise RefusalError("job")
    if request.sandbox_id is None:
        raise RefusalError("sandbox_id")
    for value in (request.workspace_id, request.object_id):
        if not re.fullmatch(UUID, value):
            raise RefusalError("object_id")
    top = "uploads" if request.kind == "parser" else "code"
    base = f"{top}/{request.workspace_id}/{request.object_id}"

    def mount(target: str, folder: str, *, read_only: bool) -> dict[str, object]:
        return {
            "Type": "volume",
            "Source": settings.storage_volume,
            "Target": target,
            "ReadOnly": read_only,
            "VolumeOptions": {"NoCopy": True, "Subpath": f"{base}/{folder}-{sandbox_id}"},
        }

    return [mount(INPUT, "in", read_only=True), mount(OUTPUT, "out", read_only=False)]
