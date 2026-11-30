# SPDX-License-Identifier: AGPL-3.0-or-later
"""The fixed container template of each sandbox kind (sandbox.md, "Isolation"; T-LCH-01, T-LCH-03).

A request carries identifiers and numbers, every one validated and bounded, and an image that must
be one of the installation's own, by digest. Nothing else reaches the container's configuration:
there is no command, mount, device, capability or runtime option in a request.
"""

from typing import Final, Literal

from datalab_common.errors import FieldProblem, ValidationFailedError
from pydantic import BaseModel, ConfigDict, Field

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
ROLE: Final = {"task": "base", "parser": "parser"}
# The fixed default limits are also the upper bounds (quotas come with WP-M7-12).
MEMORY_MB: Final = 512
PIDS: Final = 128
SCRATCH_MB: Final = 256
SECONDS: Final = 300
FILES: Final = 256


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

    kind: Literal["task", "parser"]
    image: str = Field(pattern=f"^{DIGEST.pattern}$")
    workspace_id: str = Field(pattern=IDENTIFIER)
    user_id: str = Field(pattern=IDENTIFIER)
    object_id: str = Field(pattern=IDENTIFIER)
    resources: Resources = Field(default_factory=lambda: Resources())
    token: str | None = Field(default=None, pattern=TOKEN, repr=False)
    # Chosen by the caller, so that the token it issues can name the sandbox it is for.
    sandbox_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")


def network_name(sandbox_id: str) -> str:
    """The sandbox's own network, named like its container."""
    return PREFIX + sandbox_id


def build(
    request: CreateRequest, sandbox_id: str, settings: LauncherSettings, now: float
) -> dict[str, object]:
    """The container's configuration for `request`, started at `now` (epoch seconds)."""
    if dict(settings.images).get(ROLE[request.kind]) != request.image:
        raise RefusalError("image")
    # A parser reads one file and has no network: it has no use for a credential.
    if request.kind == "parser" and request.token is not None:
        raise RefusalError("token")
    limits = request.resources
    environment = (
        []
        if request.token is None
        else [
            f"DL_SANDBOX_TOKEN={request.token}",
            f"DL_SANDBOX_URL=http://{API_ALIAS}:{settings.listener_port}",
        ]
    )
    return {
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
            "Ulimits": [{"Name": "nofile", "Soft": FILES, "Hard": FILES}],
            "Tmpfs": {
                "/scratch": f"rw,noexec,nosuid,nodev,size={limits.scratch_mb}m,uid=10001,"
                "gid=10001,mode=0700"
            },
            "RestartPolicy": {"Name": "no"},
        },
    }
