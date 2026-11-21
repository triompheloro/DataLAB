# SPDX-License-Identifier: AGPL-3.0-or-later
"""Stable links to objects and folders (FR-NAV-005; information-architecture.md, "URL scheme";
#63, decision 7). Identifiers only: a link survives rename and move, and objects never change
workspace."""

import uuid
from typing import Final

# The path segment of each type's screen.
SEGMENTS: Final = {
    "connection": "connections",
    "dataset": "datasets",
    "data_model": "models",
    "sheet": "sheets",
    "dashboard": "dashboards",
    "notebook": "notebooks",
    "experiment": "experiments",
    "registered_model": "registry",
}


def object_link(object_type: str, workspace_id: uuid.UUID, object_id: uuid.UUID) -> str:
    return f"/w/{workspace_id}/{SEGMENTS[object_type]}/{object_id}"


def folder_link(workspace_id: uuid.UUID, folder_id: uuid.UUID) -> str:
    return f"/w/{workspace_id}/f/{folder_id}"
