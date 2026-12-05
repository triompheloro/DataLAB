# SPDX-License-Identifier: AGPL-3.0-or-later
"""Settings of the launcher (deployment.md, "Configuration"; sandbox.md, "Launcher").

The images a sandbox may run are fixed by the installation, each by digest, until the environments
table exists (WP-M5-12; #185, decision 2). Development mode (the standard runtime with the default
seccomp profile) is never selected by default and is refused unless the operator allows it
(#185, decision 5). Each task sandbox has a network of its own (#185, decision 6), and every label
filter also matches the installation (decision 7).
"""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from datalab_common.config import (
    ConfigurationError,
    InvalidValueError,
    ServiceSettings,
    absolute_path,
    env,
    on_off,
    port,
)

ROLES: Final = ("base", "parser")
DIGEST: Final = re.compile(r"([a-z0-9][a-z0-9./_:-]{0,200}@)?sha256:[0-9a-f]{64}")
NAME: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,62}")


def runtime(raw: str) -> str:
    if raw not in {"gvisor", "development"}:
        raise InvalidValueError("must be gvisor or development")
    return raw


def images(raw: str) -> tuple[tuple[str, str], ...]:
    """`base=<reference>,parser=<reference>`: each reference ends with a sha256 digest."""
    found: dict[str, str] = {}
    for item in filter(None, (part.strip() for part in raw.split(","))):
        role, _, reference = item.partition("=")
        if role not in ROLES or role in found or not DIGEST.fullmatch(reference):
            raise InvalidValueError("must be base=<digest>,parser=<digest>, each image by digest")
        found[role] = reference
    return tuple(sorted(found.items()))


def name(raw: str) -> str:
    """A project or container name of the container engine."""
    if not NAME.fullmatch(raw):
        raise InvalidValueError("must be a name of letters, digits and . _ -")
    return raw


def storage_volume(raw: str) -> str:
    """The name of a volume, or nothing."""
    return name(raw) if raw else raw


@dataclass(frozen=True, slots=True)
class LauncherSettings(ServiceSettings):
    runtime: str = field(
        metadata=env(
            "DL_LAUNCHER_RUNTIME",
            parse=runtime,
            default="gvisor",
            doc="gvisor: sandboxes run under runsc; development: the standard runtime, weaker "
            "isolation, for development and tests",
        )
    )
    allow_development: bool = field(
        metadata=env(
            "DL_LAUNCHER_ALLOW_DEVELOPMENT",
            parse=on_off,
            default="off",
            doc="on lets the launcher run in development mode; a release build refuses it "
            "otherwise",
        )
    )
    images: tuple[tuple[str, str], ...] = field(
        metadata=env(
            "DL_LAUNCHER_IMAGES",
            parse=images,
            default="",
            doc="The installation's sandbox images, by digest: base=<digest>,parser=<digest>",
        )
    )
    socket: Path = field(
        metadata=env(
            "DL_LAUNCHER_SOCKET",
            parse=absolute_path,
            default="/var/run/docker.sock",
            doc="The container runtime's socket, which only the launcher mounts",
        )
    )
    installation: str = field(
        metadata=env(
            "DL_LAUNCHER_INSTALLATION",
            parse=name,
            default="datalab",
            doc="The installation's name (the Compose project): every sandbox and network is "
            "labelled with it, and the launcher touches no other installation's",
        )
    )
    api_container: str = field(
        metadata=env(
            "DL_LAUNCHER_API_CONTAINER",
            parse=name,
            default="datalab-api-1",
            doc="The API service's container, which joins each task sandbox's own network as "
            "sandbox-api",
        )
    )
    listener_port: int = field(
        metadata=env(
            "DL_LAUNCHER_LISTENER_PORT",
            parse=port,
            default="8090",
            doc="The port of the API service's sandbox listener, which sandboxes call; the same "
            "as DL_SANDBOX_PORT",
        )
    )

    storage_volume: str = field(
        metadata=env(
            "DL_LAUNCHER_STORAGE_VOLUME",
            parse=storage_volume,
            default="",
            doc="The container engine's volume that holds the file storage: a parser sandbox "
            "mounts, from it, only the folders of one upload; empty: no file can be parsed",
        )
    )

    def __post_init__(self) -> None:
        ServiceSettings.__post_init__(self)
        problems = []
        if not self.internal_tls:
            problems.append("DL_INTERNAL_TLS: the launcher accepts only mutual TLS, so it is on")
        if self.runtime == "development" and not self.allow_development:
            problems.append(
                "DL_LAUNCHER_ALLOW_DEVELOPMENT: development mode needs this operator setting"
            )
        if problems:
            raise ConfigurationError(problems)
