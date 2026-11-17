# SPDX-License-Identifier: AGPL-3.0-or-later
"""Request and response types of the auth module's endpoints (resources.md, "Session and
profile"). Requests refuse unknown fields; server-controlled fields are never read from them."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Language = Literal["en", "fr"]
Theme = Literal["light", "dark", "system"]
Density = Literal["compact", "comfortable"]
RegionalFormat = Annotated[str, StringConstraints(pattern=r"^[a-z]{2,3}(-[A-Z]{2})?$")]
DisplayName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class Preferences(BaseModel):
    """The user's own settings (FR-NAV-006, -007); absent means the default."""

    model_config = ConfigDict(extra="forbid")

    language: Language | None = None
    regional_format: RegionalFormat | None = None
    theme: Theme | None = None
    density: Density | None = None


class Workspace(BaseModel):
    id: uuid.UUID
    name: str
    is_personal: bool
    role: Literal["administrator", "editor", "viewer"]


class Profile(BaseModel):
    id: uuid.UUID
    email: str
    display_name: str
    is_platform_admin: bool
    preferences: Preferences
    workspaces: list[Workspace]


class ProfileChange(BaseModel):
    """`PATCH /me`: the fields given change; a preference given as null returns to its default."""

    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName | None = None
    language: Language | None = None
    regional_format: RegionalFormat | None = None
    theme: Theme | None = None
    density: Density | None = None


class Session(BaseModel):
    id: uuid.UUID
    created_at: datetime
    last_activity_at: datetime
    expires_at: datetime
    address: str | None
    user_agent: str | None
    two_factor: bool
    current: bool


class Sessions(BaseModel):
    items: list[Session]


class ReauthenticationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    return_to: str | None = Field(default=None, max_length=2000)


class Reauthentication(BaseModel):
    """Where the browser goes for a fresh authentication; it comes back to `return_to`."""

    location: str
