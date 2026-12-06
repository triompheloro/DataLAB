# SPDX-License-Identifier: AGPL-3.0-or-later
"""The authorisation matrix (WP-M1-11 part 2; authorization.md, "Verification"; #49).

Every declared operation of the API, called as every persona, gives the status of its row. An
operation without rows, a row without every persona, or any other status fails the suite; so does
a route that declares nothing, which also keeps the application from starting.
"""

import ipaddress
import json
import uuid
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any, ClassVar, Final

import datalab_core
import httpx
import pyarrow as pa  # type: ignore[import-untyped]  # pyarrow ships no type stubs
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from datalab_api.app import build
from datalab_api.auth import limits, sessions, signed, tokens
from datalab_api.auth import service as auth
from datalab_api.auth.oidc import Provider
from datalab_api.auth.routes import Authentication
from datalab_api.authz import service as authz
from datalab_api.db import encryption, migrate, tables
from datalab_api.events import service as event_stream
from datalab_api.settings import ApiSettings
from datalab_common import config, egress, envelope
from datalab_common.clock import ManualClock
from datalab_common.config import SecretValue
from datalab_common.database import Database
from datalab_common.testing import write_master_key
from datalab_common.testing_postgres import ScratchDatabase
from datalab_query.codegen.kit import fixture_registry
from datalab_query.connectors import Capabilities, Description, Registry, Table, Target, TestResult
from datalab_query.connectors.protocol import Column, TableRef
from fastapi import APIRouter, FastAPI, WebSocket
from fastapi.routing import APIWebSocketRoute
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import create_async_engine

pytestmark = pytest.mark.anyio

ORIGIN: Final = "https://datalab.example"
LIFETIMES: Final = sessions.Lifetimes(idle=timedelta(hours=8), maximum=timedelta(days=7))
SESSIONS: Final = ("platform", "wadmin", "editor", "viewer", "outsider", "grantee")
TOKENS: Final = ("token_read", "token_write", "token_run", "token_admin")
PERSONAS: Final = ("anonymous", *SESSIONS, "deactivated", *TOKENS)
SOMETHING: Final = str(uuid.UUID(int=7))
# The workspace of the role personas; paths naming a workspace name this one.
SHARED: Final = uuid.UUID("01900000-0000-7000-8000-000000000001")
# Members are added as the outsider and removed as the viewer.
OUTSIDER: Final = uuid.UUID("01900000-0000-7000-8000-000000000002")
VIEWER: Final = uuid.UUID("01900000-0000-7000-8000-000000000003")
# A local group, with the viewer in it.
GROUP: Final = uuid.UUID("01900000-0000-7000-8000-000000000004")
# A folder of the shared workspace, where the grantee has `edit`, and an object in it.
TOP: Final = uuid.UUID("01900000-0000-7000-8000-000000000005")
OBJECT: Final = uuid.UUID("01900000-0000-7000-8000-000000000006")
# The editor's object in the recycle bin: what restore and purge name.
BINNED: Final = uuid.UUID("01900000-0000-7000-8000-000000000007")
# A document of the shared workspace, in the same folder, whose owner is the administrator.
DOCUMENT: Final = uuid.UUID("01900000-0000-7000-8000-000000000008")
# A restore of the document's first version, waiting for the sync service.
COMMAND: Final = uuid.UUID("01900000-0000-7000-8000-000000000009")
# Two uploads of the shared workspace, uploaded by the editor and still being received.
UPLOAD: Final = uuid.UUID("01900000-0000-7000-8000-00000000000a")
OTHER_UPLOAD: Final = uuid.UUID("01900000-0000-7000-8000-00000000000b")
# A connection of the shared workspace, in the same folder, owned by the administrator: the fake
# connector below answers for it.
CONNECTION: Final = uuid.UUID("01900000-0000-7000-8000-00000000000c")
HOST: Final = "db.example.test"
# The query an operation needs, beside its path.
QUERIES: Final = {
    ("GET", "/api/v1/documents/{document_id}/content"): {"version": "draft"},
    ("GET", "/api/v1/documents/{document_id}/versions/{number}/diff"): {"against": "draft"},
    ("GET", "/api/v1/folders"): {"workspace_id": str(SHARED)},
    ("GET", "/api/v1/search"): {"q": "d"},
    ("GET", "/api/v1/connections/{connection_id}/tables"): {"schema": "public"},
    ("GET", "/api/v1/connections/{connection_id}/tables/{name}/columns"): {"schema": "public"},
    ("GET", "/api/v1/connections/{connection_id}/tables/{name}/preview"): {"schema": "public"},
}


def row(*, anonymous: int, session: int, deactivated: int, **token: int) -> dict[str, int]:
    """One operation's statuses; tokens not named get 403."""
    found = {"anonymous": anonymous, "deactivated": deactivated}
    found.update(dict.fromkeys(SESSIONS, session))
    found.update({name: token.get(name, 403) for name in TOKENS})
    return found


# The issuer does not answer in this suite: what needs it answers 503.
PUBLIC_START = dict.fromkeys(PERSONAS, 503)
PUBLIC_CALLBACK = dict.fromkeys(PERSONAS, 401)  # no sign-in state in this browser

# A platform administrator's change: a session, or a token with the `admin` scope.
PLATFORM_ONLY = {
    **row(anonymous=401, session=403, deactivated=401, token_admin=200),
    "platform": 200,
}

# What the members of the shared workspace and the grantee of its folder may view.
CAN_VIEW = {
    **row(anonymous=401, session=404, deactivated=401, token_read=200),
    "wadmin": 200,
    "editor": 200,
    "viewer": 200,
    "grantee": 200,
}
# What only `manage` allows: the members and the grantee are refused; others do not know it.
MANAGERS = {
    **row(anonymous=401, session=404, deactivated=401),
    "editor": 403,
    "viewer": 403,
    "grantee": 403,
}

MATRIX: Final[dict[tuple[str, str], dict[str, int]]] = {
    ("GET", "/api/v1/auth/start"): PUBLIC_START,
    ("GET", "/api/v1/auth/callback"): PUBLIC_CALLBACK,
    ("POST", "/api/v1/auth/logout"): row(anonymous=401, session=200, deactivated=401),
    # Session only (#86): every token is refused.
    ("GET", "/api/v1/events"): row(anonymous=401, session=200, deactivated=401),
    ("POST", "/api/v1/auth/reauthenticate"): row(anonymous=401, session=503, deactivated=401),
    ("GET", "/api/v1/me"): row(anonymous=401, session=200, deactivated=401, token_read=200),
    ("PATCH", "/api/v1/me"): row(anonymous=401, session=200, deactivated=401, token_write=200),
    ("GET", "/api/v1/me/sessions"): row(anonymous=401, session=200, deactivated=401),
    ("DELETE", "/api/v1/me/sessions/{session_id}"): row(
        anonymous=401, session=404, deactivated=401
    ),
    ("GET", "/api/v1/me/tokens"): row(anonymous=401, session=200, deactivated=401),
    ("POST", "/api/v1/me/tokens"): row(anonymous=401, session=201, deactivated=401),
    ("DELETE", "/api/v1/me/tokens/{token_id}"): row(anonymous=401, session=404, deactivated=401),
    ("GET", "/api/v1/workspaces"): row(anonymous=401, session=200, deactivated=401, token_read=200),
    # Members only: a grant inside is not membership, and the platform flag gives none.
    ("GET", "/api/v1/workspaces/{workspace_id}"): {
        **row(anonymous=401, session=404, deactivated=401, token_read=200),
        "wadmin": 200,
        "editor": 200,
        "viewer": 200,
    },
    ("PATCH", "/api/v1/workspaces/{workspace_id}"): {
        **row(anonymous=401, session=404, deactivated=401),
        "wadmin": 200,
        "editor": 403,
        "viewer": 403,
    },
    # A session only, recently authenticated: every token is refused.
    ("DELETE", "/api/v1/workspaces/{workspace_id}"): {
        **row(anonymous=401, session=404, deactivated=401),
        "wadmin": 204,
        "editor": 403,
        "viewer": 403,
    },
    ("GET", "/api/v1/workspaces/{workspace_id}/members"): {
        **row(anonymous=401, session=404, deactivated=401, token_read=200),
        "wadmin": 200,
        "editor": 200,
        "viewer": 200,
    },
    ("PUT", "/api/v1/workspaces/{workspace_id}/members/{principal_id}"): {
        **row(anonymous=401, session=404, deactivated=401),
        "wadmin": 200,
        "editor": 403,
        "viewer": 403,
    },
    ("DELETE", "/api/v1/workspaces/{workspace_id}/members/{principal_id}"): {
        **row(anonymous=401, session=404, deactivated=401),
        "wadmin": 204,
        "editor": 403,
        "viewer": 403,
    },
    # secret.manage: editors and administrators (#57, decisions 5 and 12).
    ("GET", "/api/v1/workspaces/{workspace_id}/secrets"): {
        **row(anonymous=401, session=404, deactivated=401, token_read=200),
        "wadmin": 200,
        "editor": 200,
        "viewer": 403,
    },
    ("PUT", "/api/v1/workspaces/{workspace_id}/secrets/{name}"): {
        **row(anonymous=401, session=404, deactivated=401, token_write=200),
        "wadmin": 200,
        "editor": 200,
        "viewer": 403,
    },
    # No secret of that name yet: the members who may manage secrets learn it is not there.
    ("DELETE", "/api/v1/workspaces/{workspace_id}/secrets/{name}"): {
        **row(anonymous=401, session=404, deactivated=401, token_write=404),
        "wadmin": 404,
        "editor": 404,
        "viewer": 403,
    },
    # The directory: everyone, or those who share a workspace (#57, decision 14).
    ("GET", "/api/v1/users"): row(anonymous=401, session=200, deactivated=401, token_read=200),
    ("GET", "/api/v1/users/{user_id}"): {
        **row(anonymous=401, session=200, deactivated=401, token_read=200),
        "outsider": 404,
        "grantee": 404,
    },
    ("PATCH", "/api/v1/users/{user_id}"): PLATFORM_ONLY,
    # Allowed outgoing destinations (NFR-SEC-022; #70, decision 11).
    ("GET", "/api/v1/admin/network"): PLATFORM_ONLY,
    ("PUT", "/api/v1/admin/network"): PLATFORM_ONLY,
    # Platform settings and the list of workspaces (FR-WS-022; WP-M1-32).
    ("GET", "/api/v1/admin/settings"): PLATFORM_ONLY,
    ("PATCH", "/api/v1/admin/settings"): PLATFORM_ONLY,
    ("GET", "/api/v1/admin/workspaces"): PLATFORM_ONLY,
    # The matrix's application has no administration client of an identity server (#57, 15).
    ("POST", "/api/v1/users/invitations"): {**PLATFORM_ONLY, "platform": 503, "token_admin": 503},
    ("POST", "/api/v1/users/{user_id}/deactivate"): PLATFORM_ONLY,
    ("POST", "/api/v1/users/{user_id}/reactivate"): PLATFORM_ONLY,
    ("POST", "/api/v1/users/{user_id}/reassign"): PLATFORM_ONLY,
    ("GET", "/api/v1/groups"): row(anonymous=401, session=200, deactivated=401, token_read=200),
    ("POST", "/api/v1/groups"): {**PLATFORM_ONLY, "platform": 201, "token_admin": 201},
    ("PATCH", "/api/v1/groups/{group_id}"): PLATFORM_ONLY,
    ("DELETE", "/api/v1/groups/{group_id}"): {**PLATFORM_ONLY, "platform": 204, "token_admin": 204},
    # A group's members, for platform administrators (#132; WP-M1-34).
    ("GET", "/api/v1/groups/{group_id}/members"): PLATFORM_ONLY,
    ("PUT", "/api/v1/groups/{group_id}/members/{user_id}"): {
        **PLATFORM_ONLY,
        "platform": 204,
        "token_admin": 204,
    },
    ("DELETE", "/api/v1/groups/{group_id}/members/{user_id}"): {
        **PLATFORM_ONLY,
        "platform": 204,
        "token_admin": 204,
    },
    # The catalogue (#63): the object is the administrator's, in the grantee's folder.
    ("GET", "/api/v1/folders"): row(anonymous=401, session=200, deactivated=401, token_read=200),
    ("GET", "/api/v1/folders/{folder_id}"): CAN_VIEW,
    ("POST", "/api/v1/folders"): {
        **row(anonymous=401, session=404, deactivated=401, token_write=201),
        "wadmin": 201,
        "editor": 201,
        "viewer": 403,
        "grantee": 201,
    },
    ("PATCH", "/api/v1/folders/{folder_id}"): {**MANAGERS, "wadmin": 200},
    # The folder holds the object: only an empty folder is deleted (#63, decision 4).
    ("DELETE", "/api/v1/folders/{folder_id}"): {**MANAGERS, "wadmin": 409},
    ("GET", "/api/v1/objects"): row(anonymous=401, session=200, deactivated=401, token_read=200),
    ("GET", "/api/v1/search"): row(anonymous=401, session=200, deactivated=401, token_read=200),
    # The home page: the caller's own recent objects and favourites (#63, decision 12).
    ("GET", "/api/v1/me/recent"): row(anonymous=401, session=200, deactivated=401, token_read=200),
    ("GET", "/api/v1/me/favourites"): row(
        anonymous=401, session=200, deactivated=401, token_read=200
    ),
    # Only an object the caller may view; a token without `read` sees none.
    ("PUT", "/api/v1/me/favourites/{object_id}"): {
        **row(anonymous=401, session=404, deactivated=401, token_write=404),
        "wadmin": 204,
        "editor": 204,
        "viewer": 204,
        "grantee": 204,
    },
    ("DELETE", "/api/v1/me/favourites/{object_id}"): row(
        anonymous=401, session=204, deactivated=401, token_write=204
    ),
    ("GET", "/api/v1/objects/{object_id}"): CAN_VIEW,
    ("PATCH", "/api/v1/objects/{object_id}"): {
        **row(anonymous=401, session=404, deactivated=401, token_write=200),
        "wadmin": 200,
        "editor": 200,
        "viewer": 403,
        "grantee": 200,
    },
    ("DELETE", "/api/v1/objects/{object_id}"): {**MANAGERS, "wadmin": 204},
    # The recycle bin: an editor their own objects, an administrator all (#63, decision 10).
    ("GET", "/api/v1/workspaces/{workspace_id}/recycle-bin"): {
        **row(anonymous=401, session=404, deactivated=401, token_read=200),
        "wadmin": 200,
        "editor": 200,
        "viewer": 403,
    },
    ("POST", "/api/v1/objects/{object_id}/restore"): {
        **row(anonymous=401, session=404, deactivated=401, token_write=200),
        "wadmin": 200,
        "editor": 200,
        "viewer": 403,
    },
    ("DELETE", "/api/v1/objects/{object_id}/purge"): {
        **row(anonymous=401, session=404, deactivated=401, token_write=204),
        "wadmin": 204,
        "editor": 204,
        "viewer": 403,
    },
    # Direct grants: `manage` on the target (#63, decision 9).
    ("GET", "/api/v1/objects/{object_id}/permissions"): {**MANAGERS, "wadmin": 200},
    ("PUT", "/api/v1/objects/{object_id}/permissions"): {**MANAGERS, "wadmin": 200},
    ("GET", "/api/v1/folders/{folder_id}/permissions"): {**MANAGERS, "wadmin": 200},
    ("PUT", "/api/v1/folders/{folder_id}/permissions"): {**MANAGERS, "wadmin": 200},
    # No type can be duplicated yet: whoever may view the object learns it (#63, decision 8).
    ("POST", "/api/v1/objects/{object_id}/duplicate"): {
        **row(anonymous=401, session=404, deactivated=401, token_write=409),
        "wadmin": 409,
        "editor": 409,
        "viewer": 409,
        "grantee": 409,
    },
    # Documents (WP-M1-37; #158): creation as for a folder; the draft and a write token need
    # `edit`, so the viewer knows the document and is refused; a document token is for a session.
    ("POST", "/api/v1/documents"): {
        **row(anonymous=401, session=404, deactivated=401, token_write=201),
        "wadmin": 201,
        "editor": 201,
        "viewer": 403,
        "grantee": 201,
    },
    ("GET", "/api/v1/documents/{document_id}/content"): {
        **row(anonymous=401, session=404, deactivated=401, token_read=200),
        "wadmin": 200,
        "editor": 200,
        "viewer": 403,
        "grantee": 200,
    },
    # Versions and publication (WP-M1-40): the history, the comparison, naming, validating and
    # publishing all need `edit`; a viewer reads the published content through `content`.
    ("GET", "/api/v1/documents/{document_id}/versions"): {
        **row(anonymous=401, session=404, deactivated=401, token_read=200),
        "wadmin": 200,
        "editor": 200,
        "viewer": 403,
        "grantee": 200,
    },
    ("GET", "/api/v1/documents/{document_id}/versions/{number}/diff"): {
        **row(anonymous=401, session=404, deactivated=401, token_read=200),
        "wadmin": 200,
        "editor": 200,
        "viewer": 403,
        "grantee": 200,
    },
    ("POST", "/api/v1/documents/{document_id}/versions"): {
        **row(anonymous=401, session=404, deactivated=401, token_write=201),
        "wadmin": 201,
        "editor": 201,
        "viewer": 403,
        "grantee": 201,
    },
    ("POST", "/api/v1/documents/{document_id}/validate"): {
        **row(anonymous=401, session=404, deactivated=401, token_write=200),
        "wadmin": 200,
        "editor": 200,
        "viewer": 403,
        "grantee": 200,
    },
    ("POST", "/api/v1/documents/{document_id}/publish"): {
        **row(anonymous=401, session=404, deactivated=401, token_write=200),
        "wadmin": 200,
        "editor": 200,
        "viewer": 403,
        "grantee": 200,
    },
    # Restore and discard (WP-M1-41): both change the draft, so both need `edit`; the fixture has
    # no publication, so discarding finds nothing to return to for anyone allowed (the
    # publication is made in `test_discarding_changes_for_each_persona`).
    ("POST", "/api/v1/documents/{document_id}/versions/{number}/restore"): {
        **row(anonymous=401, session=404, deactivated=401, token_write=202),
        "wadmin": 202,
        "editor": 202,
        "viewer": 403,
        "grantee": 202,
    },
    ("POST", "/api/v1/documents/{document_id}/discard-changes"): {
        **row(anonymous=401, session=404, deactivated=401, token_write=404),
        "wadmin": 404,
        "editor": 404,
        "viewer": 403,
        "grantee": 404,
    },
    ("GET", "/api/v1/documents/{document_id}/commands/{command_id}"): {
        **row(anonymous=401, session=404, deactivated=401, token_read=200),
        "wadmin": 200,
        "editor": 200,
        "viewer": 403,
        "grantee": 200,
    },
    ("POST", "/api/v1/documents/{document_id}/token"): {
        **row(anonymous=401, session=404, deactivated=401),
        "wadmin": 200,
        "editor": 200,
        "viewer": 403,
        "grantee": 200,
    },
    # By default only platform administrators create workspaces (#57, decision 3).
    ("POST", "/api/v1/workspaces"): {
        **row(anonymous=401, session=403, deactivated=401),
        "platform": 201,
    },
}


def uploader_only(editor: int) -> dict[str, int]:
    """An operation on an upload: only its uploader (the editor, whose token is `token_write`)
    knows it and gets `editor`; everyone else does not know it."""
    return {
        **row(anonymous=401, session=404, deactivated=401, token_write=editor),
        "editor": editor,
    }


# Uploads (WP-M2-03): declaring one is as creating a document at the root; the rest is the
# uploader's alone. The editor's calls end in the refusals of an upload still being received: a
# part of no bytes (422), parts missing (422), an upload not complete (409) or not parsed (409).
MATRIX.update(
    {
        ("POST", "/api/v1/uploads"): {
            **row(anonymous=401, session=404, deactivated=401, token_write=201),
            "wadmin": 201,
            "editor": 201,
            "viewer": 403,
            "grantee": 404,
        },
        ("PUT", "/api/v1/uploads/{upload_id}/parts/{number}"): uploader_only(415),
        ("POST", "/api/v1/uploads/{upload_id}/complete"): uploader_only(422),
        ("POST", "/api/v1/uploads/{upload_id}/inspect"): uploader_only(409),
        ("POST", "/api/v1/uploads/{upload_id}/parse"): uploader_only(409),
        ("POST", "/api/v1/uploads/{upload_id}/replace"): uploader_only(409),
    }
)


def using_a_connection(administrator: int = 200) -> dict[str, int]:
    """Testing, browsing or previewing a connection (`connection.use`, FR-PREP-009): only a
    workspace administrator holds it by default, and everyone who can see the connection but is not
    one is refused; those who do not know it are told so. The editor's tokens are the editor's."""
    return {
        **row(anonymous=401, session=404, deactivated=401),
        "wadmin": administrator,
        "editor": 403,
        "viewer": 403,
        "grantee": 403,
    }


# Connections (WP-M2-04): created and tested like a document at the root; seen by those who see
# the object; used only with `connection.use`.
MATRIX.update(
    {
        ("GET", "/api/v1/connector-types"): row(
            anonymous=401, session=200, deactivated=401, token_read=200
        ),
        # The step type catalogue (WP-M2-09): the same for everyone who is signed in.
        ("GET", "/api/v1/step-types"): row(
            anonymous=401, session=200, deactivated=401, token_read=200
        ),
        # Code from parameters and parameters from code (WP-M2-24): read-only, for everyone who
        # is signed in; a token needs the read scope.
        ("POST", "/api/v1/steps/generate"): row(
            anonymous=401, session=200, deactivated=401, token_read=200
        ),
        ("POST", "/api/v1/steps/match"): row(
            anonymous=401, session=200, deactivated=401, token_read=200
        ),
        ("POST", "/api/v1/connections"): {
            **row(anonymous=401, session=404, deactivated=401, token_write=201),
            "wadmin": 201,
            "editor": 201,
            "viewer": 403,
            "grantee": 201,
        },
        ("POST", "/api/v1/connections/test"): {
            **row(anonymous=401, session=404, deactivated=401, token_write=200),
            "wadmin": 200,
            "editor": 200,
            "viewer": 403,
            "grantee": 404,
        },
        ("GET", "/api/v1/connections/{connection_id}"): CAN_VIEW,
        ("PATCH", "/api/v1/connections/{connection_id}"): {
            **row(anonymous=401, session=404, deactivated=401, token_write=200),
            "wadmin": 200,
            "editor": 200,
            "viewer": 403,
            "grantee": 200,
        },
        ("POST", "/api/v1/connections/{connection_id}/test"): using_a_connection(),
        ("GET", "/api/v1/connections/{connection_id}/schemas"): using_a_connection(),
        ("GET", "/api/v1/connections/{connection_id}/tables"): using_a_connection(),
        ("GET", "/api/v1/connections/{connection_id}/tables/{name}/columns"): using_a_connection(),
        ("GET", "/api/v1/connections/{connection_id}/tables/{name}/preview"): using_a_connection(),
    }
)


SOURCE: Final = {"host": HOST, "port": 5432, "database": "crm", "tls": {"verify": True}}
UNSAVED: Final = {
    "workspace_id": str(SHARED),
    "connection_type": "fake",
    "settings": SOURCE,
    "credentials": {"user": "reader", "password": "placeholder-pw"},
}


STEP_CONTEXT: Final = {"inputs": [{"name": "input"}], "output": "paid_orders"}


def bodies(clock: ManualClock) -> dict[tuple[str, str], Any]:
    """A valid body for each operation that takes one."""
    return {
        ("POST", "/api/v1/steps/generate"): {
            "type": "fixture.select",
            "type_version": 1,
            "params": {"columns": ["Status"]},
            "language": "sql",
            "context": STEP_CONTEXT,
        },
        ("POST", "/api/v1/steps/match"): {
            "type": "fixture.select",
            "language": "sql",
            "code": 'SELECT "Status"\nFROM {input}',
            "context": STEP_CONTEXT,
        },
        ("POST", "/api/v1/auth/reauthenticate"): {},
        ("PATCH", "/api/v1/me"): {"theme": "dark"},
        ("POST", "/api/v1/workspaces"): {"name": "Matrix"},
        ("PATCH", "/api/v1/users/{user_id}"): {"attributes": {"region": "emea"}},
        ("PATCH", "/api/v1/admin/settings"): {"workspace_creation": "platform_admins"},
        ("PUT", "/api/v1/admin/network"): {
            "items": [{"purpose": "webhook", "host": "hooks.example.org", "ports": [443]}]
        },
        ("POST", "/api/v1/users/{user_id}/reassign"): {"owner_id": str(OUTSIDER)},
        ("POST", "/api/v1/groups"): {"name": "Matrix"},
        ("POST", "/api/v1/documents"): {
            "kind": "scratch",
            "name": "Matrix",
            "workspace_id": str(SHARED),
            "folder_id": str(TOP),
        },
        ("POST", "/api/v1/uploads"): {
            "workspace_id": str(SHARED),
            "filename": "matrix.csv",
            "size_bytes": 10,
        },
        ("POST", "/api/v1/uploads/{upload_id}/replace"): {"replaces": str(OTHER_UPLOAD)},
        ("POST", "/api/v1/connections"): {
            **UNSAVED,
            "folder_id": str(TOP),
            "name": "Matrix",
        },
        ("POST", "/api/v1/connections/test"): UNSAVED,
        ("PATCH", "/api/v1/connections/{connection_id}"): {"settings": SOURCE},
        ("POST", "/api/v1/documents/{document_id}/token"): {"access": "write"},
        ("POST", "/api/v1/documents/{document_id}/versions"): {"name": "Matrix"},
        ("POST", "/api/v1/folders"): {
            "workspace_id": str(SHARED),
            "parent_id": str(TOP),
            "name": "New",
        },
        ("PATCH", "/api/v1/folders/{folder_id}"): {"name": "Renamed"},
        ("PATCH", "/api/v1/objects/{object_id}"): {"description": "Matrix"},
        ("PUT", "/api/v1/objects/{object_id}/permissions"): {"items": []},
        ("PUT", "/api/v1/folders/{folder_id}/permissions"): {"items": []},
        ("POST", "/api/v1/objects/{object_id}/duplicate"): {},
        ("POST", "/api/v1/users/invitations"): {"email": "m@example.org", "display_name": "M"},
        ("PATCH", "/api/v1/groups/{group_id}"): {"name": "Renamed"},
        ("PATCH", "/api/v1/workspaces/{workspace_id}"): {"description": "Matrix"},
        ("PUT", "/api/v1/workspaces/{workspace_id}/secrets/{name}"): {"value": "s3cret"},
        ("PUT", "/api/v1/workspaces/{workspace_id}/members/{principal_id}"): {
            "principal_type": "user",
            "role": "viewer",
        },
        ("POST", "/api/v1/me/tokens"): {
            "name": "matrix",
            "scopes": ["read"],
            "expires_at": (clock.now() + timedelta(days=1)).isoformat(),
        },
    }


class Fake:
    """A connector that talks to nothing: one source, one table."""

    type_id: ClassVar[str] = "fake"
    display_name: ClassVar[str] = "Fake"

    def config_schema(self) -> dict[str, Any]:
        return {"type": "object"}

    def capabilities(self) -> Capabilities:
        return Capabilities("duckdb", frozenset())

    def test(self, target: Target) -> TestResult:
        return TestResult(latency_ms=1, table_count=1)

    def describe(
        self, target: Target, *, schema: str | None = None, table: str | None = None
    ) -> Description:
        if schema is None:
            return Description(schemas=("public",))
        if table is None:
            return Description(tables=(Table("orders", "table"),))
        return Description(columns=(Column("id", "integer", False, 1),))

    def read(
        self, target: Target, table: TableRef, columns: Sequence[str], limit: int
    ) -> Iterator[pa.RecordBatch]:
        return iter([pa.RecordBatch.from_arrays([pa.array([1])], names=["id"])])


@dataclass
class Site:
    database: ScratchDatabase
    clock: ManualClock
    transport: httpx.ASGITransport
    app: FastAPI
    credentials: dict[str, dict[str, str]]
    cookies: dict[str, str]

    def client(self, persona: str) -> httpx.AsyncClient:
        client = httpx.AsyncClient(
            transport=self.transport, base_url=ORIGIN, headers=self.credentials.get(persona, {})
        )
        if persona in self.cookies:
            client.cookies.set(sessions.COOKIE, self.cookies[persona], domain="datalab.example")
        return client


async def _people(
    database: ScratchDatabase, clock: ManualClock, masters: envelope.MasterKeys
) -> tuple[dict[str, str], dict[str, dict[str, str]]]:
    """The personas of authorization.md, "Verification", with their credentials."""
    ids = {name: uuid.uuid7() for name in (*SESSIONS, "deactivated")}
    ids.update(outsider=OUTSIDER, viewer=VIEWER)
    shared, other, top = SHARED, uuid.uuid7(), TOP
    cookies: dict[str, str] = {}
    headers: dict[str, dict[str, str]] = {}
    async with database.transaction() as connection:
        for name, user_id in ids.items():
            await connection.execute(
                insert(tables.user).values(
                    id=user_id,
                    email=f"{name}@example.org",
                    display_name=name,
                    subject=name,
                    origin="federated",
                    is_platform_admin=name == "platform",
                    status="deactivated" if name == "deactivated" else "active",
                )
            )
        await connection.execute(
            insert(tables.workspace), [{"id": shared, "name": "shared"}, {"id": other, "name": "o"}]
        )
        for name, role, workspace in (
            ("wadmin", "administrator", shared),
            ("editor", "editor", shared),
            ("viewer", "viewer", shared),
            ("deactivated", "editor", shared),
            ("outsider", "administrator", other),
        ):
            await connection.execute(
                insert(tables.workspace_member).values(
                    workspace_id=workspace,
                    principal_id=ids[name],
                    principal_type="user",
                    role=role,
                )
            )
        await connection.execute(insert(tables.group).values(id=GROUP, name="g", origin="local"))
        await connection.execute(insert(tables.group_member).values(group_id=GROUP, user_id=VIEWER))
        await connection.execute(
            insert(tables.folder).values(id=top, workspace_id=shared, name="t")
        )
        await connection.execute(
            insert(tables.object_).values(
                id=OBJECT,
                workspace_id=shared,
                folder_id=top,
                type="dashboard",
                name="d",
                owner_id=ids["wadmin"],
            )
        )
        await connection.execute(
            insert(tables.object_).values(
                id=DOCUMENT,
                workspace_id=shared,
                folder_id=top,
                type="sheet",
                name="doc",
                owner_id=ids["wadmin"],
            )
        )
        await connection.execute(
            insert(tables.document).values(
                id=DOCUMENT,
                workspace_id=shared,
                kind="scratch",
                schema_version=1,
                snapshot=datalab_core.create("scratch", 1),
            )
        )
        await connection.execute(
            insert(tables.doc_version).values(
                id=uuid.uuid7(),
                document_id=DOCUMENT,
                workspace_id=shared,
                number=1,
                state=datalab_core.create("scratch", 1),
                materialised=datalab_core.materialise(
                    "scratch", datalab_core.create("scratch", 1), []
                ),
                covered_seq=0,
                kind="automatic",
            )
        )
        await connection.execute(
            insert(tables.object_).values(
                id=CONNECTION,
                workspace_id=shared,
                folder_id=top,
                type="connection",
                name="crm",
                owner_id=ids["wadmin"],
            )
        )
        sealer = envelope.Envelope(masters, encryption.DatabaseKeys(connection))
        sealed = await sealer.encrypt(
            envelope.Scope(shared),
            "credentials_enc",
            CONNECTION,
            SecretValue(json.dumps({"user": "reader", "password": "placeholder-pw"})),
        )
        await connection.execute(
            insert(tables.connection).values(
                id=CONNECTION,
                workspace_id=shared,
                driver="fake",
                settings=SOURCE,
                credentials_enc=sealed,
            )
        )
        for upload_id in (UPLOAD, OTHER_UPLOAD):
            await connection.execute(
                insert(tables.upload).values(
                    id=upload_id,
                    workspace_id=shared,
                    uploader_id=ids["editor"],
                    filename="matrix.csv",
                    size_bytes=10,
                    part_bytes=16 * 1024 * 1024,
                )
            )
        await connection.execute(
            insert(tables.doc_command).values(
                id=COMMAND,
                document_id=DOCUMENT,
                workspace_id=shared,
                kind="restore",
                version_number=1,
                requested_by=ids["wadmin"],
            )
        )
        await connection.execute(
            insert(tables.object_).values(
                id=BINNED,
                workspace_id=shared,
                type="sheet",
                name="old",
                owner_id=ids["editor"],
                deleted_at=clock.now(),
            )
        )
        await connection.execute(
            insert(tables.permission).values(
                id=uuid.uuid7(),
                workspace_id=shared,
                target_id=top,
                target_type="folder",
                principal_id=ids["grantee"],
                principal_type="user",
                level="edit",
            )
        )
        for name in (*SESSIONS, "deactivated"):
            opened = await sessions.open_session(
                connection,
                user_id=ids[name],
                method="federated",
                two_factor=False,
                idp_session_id=None,
                address=None,
                user_agent=None,
                now=clock.now(),
                lifetimes=LIFETIMES,
            )
            cookies[name] = opened.token
            headers[name] = {
                "Origin": ORIGIN,
                sessions.CSRF_HEADER: sessions.csrf_token(opened.token),
            }
        for name in TOKENS:
            value = tokens.new_value()
            scope = name.removeprefix("token_")
            await connection.execute(
                insert(tables.api_token).values(
                    id=uuid.uuid7(),
                    user_id=ids["platform" if scope == "admin" else "editor"],
                    name=name,
                    token_hash=sessions.digest(value),
                    scopes=[scope],
                    created_at=clock.now(),
                    expires_at=clock.now() + timedelta(days=1),
                )
            )
            headers[name] = {"Authorization": f"Bearer {value}"}
    return cookies, headers


@pytest.fixture
async def site(
    database: ScratchDatabase, clock: ManualClock, tmp_path: Path
) -> AsyncIterator[Site]:
    await migrate.upgrade(database.engine)

    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no issuer in this suite")

    http = httpx.AsyncClient(transport=httpx.MockTransport(unreachable))
    authentication = Authentication(
        database=database.runtime(),
        provider=Provider(
            issuer="https://sso.example",
            discovery="https://sso.example/.well-known/openid-configuration",
            client_id="datalab",
            client_secret=SecretValue("s"),
            redirect_uri=f"{ORIGIN}/api/v1/auth/callback",
            groups_claim="groups",
            http=http,
            now=lambda: clock.now().timestamp(),
        ),
        clock=clock,
        lifetimes=LIFETIMES,
        origin=ORIGIN,
        method="federated",
        # The suite signs in far more often than a person; the limits are tested elsewhere.
        rates=limits.Rates.per_minute(sign_in=10_000, api_token=10_000, session=10_000),
    )
    settings = config.load(
        ApiSettings,
        {"DL_STORAGE_PATH": str(tmp_path / "storage"), "DL_HOSTNAME": "datalab.example"},
    )
    write_master_key(tmp_path / "secrets")
    masters = envelope.MasterKeys.load(tmp_path / "secrets" / envelope.MASTER_FOLDER)
    app = build(
        settings,
        database.runtime(),
        clock=clock,
        authentication=authentication,
        masters=masters,
        signing=signed.SigningKeys(current=Ed25519PrivateKey.generate()),
        # The event stream ends at once, so that its row reads a whole answer.
        event_timing=event_stream.Timing(keep_alive=0.01, lifetime=0.01, retry=0.01, block_ms=1),
    )
    # The source of the connections is a fake that answers like one, at an address the guard allows.
    found = Registry()
    found.add(Fake())
    app.state.connectors = found
    app.state.step_types = fixture_registry()
    app.state.egress_operator = (egress.Destination("data_source", HOST, frozenset({5432})),)

    async def resolver(name: str, port: int) -> list[egress.Address]:
        return [ipaddress.ip_address("203.0.113.50")]

    app.state.egress_guard = lambda allowed: egress.Guard(
        allowed, resolver=resolver, container_networks=()
    )
    transport = httpx.ASGITransport(app=app, client=("203.0.113.7", 50000))
    cookies, headers = await _people(database, clock, masters)
    yield Site(database, clock, transport, app, headers, cookies)
    await http.aclose()


def unconnected(tmp_path: Path) -> tuple[ApiSettings, Database]:
    """Settings and a database that is never reached: enough to build the application."""
    settings = config.load(ApiSettings, {"DL_STORAGE_PATH": str(tmp_path / "storage")})
    return settings, Database(create_async_engine("postgresql+asyncpg://datalab@127.0.0.1:1/x"))


def path_of(method: str, template: str) -> str:
    principal = OUTSIDER if method == "PUT" else VIEWER
    binned = template.endswith(("/restore", "/purge"))
    return (
        template.replace("{connection_id}", str(CONNECTION))
        .replace("/tables/{name}/", "/tables/orders/")
        .replace("{principal_id}", str(principal))
        .replace("{user_id}", str(VIEWER))
        .replace("{group_id}", str(GROUP))
        .replace("{name}", "WAREHOUSE_PASSWORD")
        .replace("{session_id}", SOMETHING)
        .replace("{token_id}", SOMETHING)
        .replace("{workspace_id}", str(SHARED))
        .replace("{folder_id}", str(TOP))
        .replace("{document_id}", str(DOCUMENT))
        .replace("{upload_id}", str(UPLOAD))
        .replace("{number}", "1")
        .replace("{command_id}", str(COMMAND))
        .replace("{object_id}", str(BINNED if binned else OBJECT))
    )


@pytest.mark.req("FR-WS-030")
def test_every_declared_operation_has_a_row_for_every_persona(tmp_path: Path) -> None:
    app = build(*unconnected(tmp_path))
    declared = authz.declared(app)
    assert set(declared) == set(MATRIX), "an operation without rows, or rows without operation"
    for operation, statuses in MATRIX.items():
        assert set(statuses) == set(PERSONAS), operation


@pytest.mark.req("FR-WS-030")
@pytest.mark.parametrize("persona", PERSONAS)
@pytest.mark.parametrize(("method", "template"), list(MATRIX))
async def test_each_persona_gets_the_status_of_its_row(
    site: Site, method: str, template: str, persona: str
) -> None:
    body = bodies(site.clock).get((method, template))
    async with site.client(persona) as client:
        answer = await client.request(
            method,
            path_of(method, template),
            params=QUERIES.get((method, template)),
            **({"json": body} if body is not None else {}),
        )
    assert answer.status_code == MATRIX[(method, template)][persona], answer.text


# --- Criterion 6: a route that declares nothing stops the application ---------------------


@pytest.mark.req("FR-WS-030")
def test_the_declarations_name_a_requirement_and_a_token_scope(tmp_path: Path) -> None:
    app = build(*unconnected(tmp_path))
    declared = authz.declared(app)
    assert declared[("GET", "/api/v1/me")] == ("signed in", "read")
    assert declared[("PATCH", "/api/v1/me")] == ("signed in", "write")
    assert declared[("POST", "/api/v1/me/tokens")] == (
        "signed in, recent authentication to create",
        None,
    )
    assert declared[("GET", "/api/v1/auth/start")] == ("—", None)
    assert app.openapi()["paths"]["/api/v1/me"]["get"]["x-datalab-scope"] == "read"


@pytest.mark.req("FR-WS-030")
def test_an_undeclared_route_keeps_the_application_from_starting(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    extra = APIRouter(prefix="/api/v1/extra")

    @extra.get("")
    async def undeclared() -> dict[str, str]:
        return {}

    original: Callable[..., Any] = auth.profile_router.routes.copy  # keep the real routes
    monkeypatch.setattr(auth.profile_router, "routes", [*original(), *extra.routes])
    with pytest.raises(authz.UndeclaredRouteError, match="GET /api/v1/extra"):
        build(*unconnected(tmp_path))


@pytest.mark.req("FR-WS-030")
def test_an_api_route_that_cannot_declare_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    async def talk(websocket: WebSocket) -> None:
        await websocket.close()

    original = list(auth.profile_router.routes)
    socket = APIWebSocketRoute("/api/v1/me/socket", talk)
    monkeypatch.setattr(auth.profile_router, "routes", [*original, socket])
    with pytest.raises(authz.UndeclaredRouteError, match="APIWebSocketRoute /api/v1/me/socket"):
        build(*unconnected(tmp_path))


@pytest.mark.req("FR-WS-030")
def test_an_unknown_requirement_or_scope_is_refused() -> None:
    with pytest.raises(ValueError, match="requirement"):
        authz.requires("anyone at all", scope=None)
    with pytest.raises(ValueError, match="scope"):
        authz.requires("signed in", scope="everything")  # type: ignore[arg-type]


# --- The published content, which is what a viewer reads (WP-M1-40 review, N5) -----------


@pytest.mark.req("FR-COLLAB-010", "FR-WS-030")
@pytest.mark.parametrize("persona", SESSIONS)
async def test_the_default_content_is_the_published_one_for_each_persona(
    site: Site, persona: str
) -> None:
    path = path_of("GET", "/api/v1/documents/{document_id}/content")
    expected_after = {**dict.fromkeys(SESSIONS, 404), "wadmin": 200, "editor": 200}
    expected_after |= {"viewer": 200, "grantee": 200}
    async with site.client(persona) as client:
        before = await client.get(path)
    assert before.status_code == 404
    async with site.client("editor") as editor:
        assert (
            await editor.post(path_of("POST", "/api/v1/documents/{document_id}/publish"))
        ).status_code == 200
    async with site.client(persona) as client:
        after = await client.get(path)
    assert after.status_code == expected_after[persona]


@pytest.mark.req("FR-VER-003", "FR-WS-030")
@pytest.mark.parametrize("persona", SESSIONS)
async def test_discarding_changes_for_each_persona(site: Site, persona: str) -> None:
    """Once something is published, whoever may edit the document may return the draft to it."""
    path = path_of("POST", "/api/v1/documents/{document_id}/discard-changes")
    async with site.client("editor") as editor:
        assert (
            await editor.post(path_of("POST", "/api/v1/documents/{document_id}/publish"))
        ).status_code == 200
    async with site.client(persona) as client:
        answer = await client.post(path)
    expected = {**dict.fromkeys(SESSIONS, 404), "wadmin": 202, "editor": 202}
    expected |= {"viewer": 403, "grantee": 202}
    assert answer.status_code == expected[persona], answer.text
