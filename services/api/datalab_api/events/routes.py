# SPDX-License-Identifier: AGPL-3.0-or-later
"""`GET /api/v1/events`: the server event stream of a signed-in tab (realtime.md, "Server
events"). Session only: a personal token is refused with 403, as for the other session-only
endpoints (authentication.md, "Session only")."""

import uuid
from typing import Annotated, Final

from datalab_common import events
from datalab_common.errors import MalformedRequestError
from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import StreamingResponse

from datalab_api.auth import service as auth
from datalab_api.authz import service as authz
from datalab_api.events.stream import Tab, Timing, stream

router = APIRouter(prefix="/api/v1", tags=["events"])
MAX_WATCHED: Final = 50
# Each list is bounded, and so is their total (realtime.md, "Limits").
Watched = Annotated[list[uuid.UUID] | None, Query(max_length=MAX_WATCHED)]


@router.get(
    "/events",
    openapi_extra=authz.requires("signed in", scope=None),
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "The events of this tab, as server-sent events",
            "content": {"text/event-stream": {"schema": {"type": "string"}}},
        }
    },
)
async def event_stream(
    request: Request,
    context: auth.Context,
    user: auth.User,
    workspace_id: Watched = None,
    object_id: Watched = None,
    job_id: Watched = None,
    last_event_id: Annotated[str | None, Header(max_length=64)] = None,
) -> StreamingResponse:
    """The events for this tab, from `Last-Event-ID` when it resumes."""
    watched = [*(workspace_id or []), *(object_id or []), *(job_id or [])]
    if len(watched) > MAX_WATCHED:
        raise MalformedRequestError()
    channel = events.channel(request.app)
    tab = Tab(user.session.user_id, user.session.session_id, frozenset(watched))
    if not await channel.open_stream(tab.user_id, tab.key):
        raise events.TooManyStreamsError()
    timing: Timing = request.app.state.event_timing

    async def ended() -> str | None:
        return await auth.session_ended(context, tab.session_id)

    body = stream(
        channel, context.database, tab, last_event_id=last_event_id, timing=timing, ended=ended
    )
    return StreamingResponse(
        body,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
