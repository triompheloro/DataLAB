# SPDX-License-Identifier: AGPL-3.0-or-later
"""Settings of the API service (deployment.md, "Configuration")."""

from dataclasses import dataclass, field
from pathlib import Path

from datalab_common.config import ServiceSettings, absolute_path, env


@dataclass(frozen=True, slots=True)
class ApiSettings(ServiceSettings):
    storage_path: Path = field(
        metadata=env(
            "DL_STORAGE_PATH",
            parse=absolute_path,
            default="/var/lib/datalab/storage",
            doc="Root of the file storage volume (extracts, uploads, models, outputs)",
        )
    )
    audit_anchor_path: Path = field(
        metadata=env(
            "DL_AUDIT_ANCHOR_PATH",
            parse=absolute_path,
            default="/var/lib/datalab/audit",
            doc="Folder of the audit anchor: the latest checkpoint, kept outside the database",
        )
    )
