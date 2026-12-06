# SPDX-License-Identifier: AGPL-3.0-or-later
"""The sandboxes the API service has started: their tokens, and the built-in task end to end
(sandbox.md; NFR-SEC-020, NFR-SEC-021).

The API service chooses the sandbox's identifier, issues its token, asks the launcher for the
sandbox and writes `sandbox.started` in the same transaction as the launcher call: a sandbox the
event cannot record is stopped, and an event is never written for one that did not start. The task
is awaited by asking the launcher how the sandbox is doing; the launcher reports a reaping the same
way, in the answer. The sandbox is then stopped and `sandbox.stopped` written with the launcher's
reason, in the transaction of the stop. The launcher is the one record of which sandboxes live, so
that any process of the API service agrees: a token is good while its sandbox exists there.
"""

import asyncio
import contextlib
import json
import uuid
from collections.abc import Awaitable, Callable, Mapping
from datetime import timedelta
from typing import Final

from datalab_common.clock import Clock
from datalab_common.database import Database
from datalab_common.logs import get_logger

from datalab_api.audit import service as audit
from datalab_api.audit.schemas import Actor, Auth, Entry
from datalab_api.auth import service as auth
from datalab_api.documents import service as documents
from datalab_api.prepare import service as prepare
from datalab_api.sandbox_api import tokens
from datalab_api.sandbox_api.launcher import LauncherClient, LauncherStatus, UnavailableError
from datalab_api.sandbox_api.schemas import Subject, TaskResult

log = get_logger(__name__)
# The built-in task has this long, from its start; the launcher removes it when it is up.
TASK_SECONDS: Final = 30
# A parser sandbox has the most the launcher's template allows (WP-M2-03).
PARSE_SECONDS: Final = 300
POLL_SECONDS: Final = 0.2
FINISHED: Final = frozenset({"exited", "stopped"})


class SandboxError(Exception):
    """What a caller of a sandbox is told, never what the sandbox or the launcher printed."""

    code = "sandbox_error"


class SandboxUnavailableError(SandboxError):
    """The sandbox could not be started, reached or stopped."""

    code = "sandbox_unavailable"


class TaskLimitError(SandboxError):
    """The task used more than its limit allows: `time_limit` or `resource_limit` (memory)."""

    code = "sandbox_limit"

    def __init__(self, reason: str) -> None:
        super().__init__(f"the task stopped at its limit: {reason}")
        self.reason = reason


class TaskFailedError(SandboxError):
    """The task ended with an error: the exit code is all that is said of it."""

    code = "task_failed"

    def __init__(self, exit_code: int | None) -> None:
        super().__init__(f"the task ended with an error (exit code {exit_code})")
        self.exit_code = exit_code


class UnknownSandboxError(SandboxError):
    """No such sandbox lives: it was stopped, or never started by this service."""

    code = "unknown_sandbox"


class TokenRejectedError(SandboxError):
    """A token the listener does not accept; `reason` is for the audit log only."""

    code = "token_rejected"

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class Sandboxes:
    def __init__(
        self,
        signing: documents.Signing,
        clock: Clock,
        launcher: LauncherClient | None,
        images: Mapping[str, str],
    ) -> None:
        self.signing = signing
        self.clock = clock
        self.launcher = launcher
        self.images = images
        self.sleep: Callable[[float], Awaitable[None]] = asyncio.sleep

    # --- Tokens ---

    def issue(self, subject: Subject) -> str:
        if self.signing.keys is None or self.signing.issuer is None:
            raise SandboxUnavailableError("no signing key")
        return tokens.issue(self.signing.keys, self.signing.issuer, subject, self.clock.now())

    async def _lives(self, sandbox_id: str) -> LauncherStatus | None:
        """The launcher's account of a sandbox that lives (not one that was removed)."""
        if self.launcher is None:
            return None
        try:
            found = await self.launcher.status(sandbox_id)
        except UnavailableError:
            return None
        return found if found is not None and found.state != "stopped" else None

    async def renew(self, sandbox_id: str) -> str:
        """A new token for a sandbox that lives; the old one runs out on its own."""
        found = await self._lives(sandbox_id)
        if found is None:
            raise UnknownSandboxError()
        return self.issue(
            Subject(
                uuid.UUID(found.user_id),
                uuid.UUID(found.workspace_id),
                uuid.UUID(found.object_id),
                sandbox_id,
            )
        )

    async def authenticate(self, token: str, source: str | None = None) -> Subject:
        """The subject of a token that is valid, of a sandbox that lives, for the user, the
        workspace and the object the launcher started it for."""
        if self.signing.keys is None or self.signing.issuer is None:
            raise TokenRejectedError("key")
        try:
            subject = tokens.verify(self.signing.keys, self.signing.issuer, token, self.clock.now())
        except auth.signed.SignedTokenError as error:
            raise TokenRejectedError(error.reason) from None
        found = await self._lives(subject.sandbox_id)
        if found is None:
            raise TokenRejectedError("sandbox_ended")
        if (found.user_id, found.workspace_id, found.object_id) != (
            str(subject.user_id),
            str(subject.workspace_id),
            str(subject.object_id),
        ):
            raise TokenRejectedError("binding")
        # The listener is reached from the sandboxes' networks only: a call must come from the
        # address the sandbox has on its own network, not from the internal network or another.
        if found.address is None or source != found.address:
            raise TokenRejectedError("address")
        return subject

    # --- The built-in task ---

    async def run_task(
        self,
        database: Database,
        *,
        user_id: uuid.UUID,
        workspace_id: uuid.UUID,
        object_id: uuid.UUID,
    ) -> TaskResult:
        """Start a task sandbox for `user_id` on `object_id`, run the built-in task, return its
        result and stop the sandbox. A limit reached or an error gives a SandboxError."""
        image = self.images.get("base")
        if self.launcher is None or image is None:
            raise SandboxUnavailableError("no launcher or no task image")
        identifier = uuid.uuid4()
        subject = Subject(user_id, workspace_id, object_id, identifier.hex)
        token = self.issue(subject)
        await self._start(database, subject, identifier, token, image)
        finished: LauncherStatus | None = None
        try:
            finished = await self._await(subject.sandbox_id)
        finally:
            reason = await self._finish(database, subject, identifier, finished)
        return self._outcome(identifier, finished, reason)

    async def run_parser(
        self,
        database: Database,
        *,
        user_id: uuid.UUID,
        workspace_id: uuid.UUID,
        upload_id: uuid.UUID,
        identifier: uuid.UUID,
        job: str,
    ) -> LauncherStatus:
        """Start a parser sandbox, which has no token and no network, for the upload's file
        (the caller has prepared the folders named by `identifier`), wait for it and stop it. A
        limit reached or an error gives a SandboxError; otherwise the launcher's last account of
        the sandbox, whose results are in the folder the caller prepared."""
        image = self.images.get("parser")
        if self.launcher is None or image is None:
            raise SandboxUnavailableError("no launcher or no parser image")
        subject = Subject(user_id, workspace_id, upload_id, identifier.hex)
        await self._start(database, subject, identifier, None, image, kind="parser", job=job)
        finished: LauncherStatus | None = None
        try:
            finished = await self._await(subject.sandbox_id, PARSE_SECONDS)
        finally:
            reason = await self._finish(database, subject, identifier, finished, kind="parser")
        self._outcome_of_parser(finished, reason)
        assert finished is not None  # noqa: S101 - `_outcome_of_parser` refuses a lost sandbox
        return finished

    async def run_code(
        self,
        database: Database,
        *,
        user_id: uuid.UUID,
        workspace_id: uuid.UUID,
        recipe_id: uuid.UUID,
        identifier: uuid.UUID,
    ) -> LauncherStatus:
        """Start a code sandbox of the base image for a Python step, which has no token and no
        network, wait for it and stop it (the caller has prepared the folders named by
        `identifier`). A limit reached or an error gives a SandboxError; otherwise the launcher's
        last account of it, whose results are in the folder the caller prepared."""
        image = self.images.get("base")
        if self.launcher is None or image is None:
            raise SandboxUnavailableError("no launcher or no base image")
        subject = Subject(user_id, workspace_id, recipe_id, identifier.hex)
        await self._start(database, subject, identifier, None, image, kind="code")
        finished: LauncherStatus | None = None
        try:
            finished = await self._await(subject.sandbox_id, PARSE_SECONDS)
        finally:
            reason = await self._finish(database, subject, identifier, finished, kind="code")
        self._outcome_of_parser(finished, reason)
        assert finished is not None  # noqa: S101 - `_outcome_of_parser` refuses a lost sandbox
        return finished

    async def _start(
        self,
        database: Database,
        subject: Subject,
        identifier: uuid.UUID,
        token: str | None,
        image: str,
        *,
        kind: str = "task",
        job: str | None = None,
    ) -> None:
        assert self.launcher is not None  # noqa: S101 - checked by the caller
        try:
            async with database.transaction() as connection:
                await self.launcher.create(
                    sandbox_id=subject.sandbox_id,
                    workspace_id=str(subject.workspace_id),
                    user_id=str(subject.user_id),
                    object_id=str(subject.object_id),
                    image=image,
                    token=token,
                    seconds=TASK_SECONDS if kind == "task" else PARSE_SECONDS,
                    kind=kind,
                    job=job,
                )
                await audit.record(
                    connection,
                    self._entry("sandbox.started", subject, identifier, None, kind),
                    clock=self.clock,
                )
        except BaseException as error:
            # The action and its event commit together or not at all: a sandbox the event does
            # not record is not left running.
            with contextlib.suppress(Exception):
                await asyncio.shield(self.launcher.stop(subject.sandbox_id))
            if isinstance(error, UnavailableError):
                raise SandboxUnavailableError(str(error)) from None
            raise

    async def _await(self, sandbox_id: str, seconds: int = TASK_SECONDS) -> LauncherStatus | None:
        """How the sandbox is when it has finished or its time is up (None: the launcher lost
        it)."""
        assert self.launcher is not None  # noqa: S101 - checked by the caller
        deadline = self.clock.now() + timedelta(seconds=seconds)
        while True:
            try:
                found = await self.launcher.status(sandbox_id)
            except UnavailableError as error:
                raise SandboxUnavailableError(str(error)) from None
            if found is None or found.state in FINISHED or self.clock.now() >= deadline:
                return found
            await self.sleep(POLL_SECONDS)

    async def _finish(
        self,
        database: Database,
        subject: Subject,
        identifier: uuid.UUID,
        found: LauncherStatus | None,
        *,
        kind: str = "task",
    ) -> str:
        """Stop the sandbox and write `sandbox.stopped` in the same transaction; the reason is
        the launcher's. One the launcher already removed is recorded with the reason it gives."""
        assert self.launcher is not None  # noqa: S101 - checked by the caller
        async with database.transaction() as connection:
            if found is not None and found.state == "stopped":
                reason = found.reason or "orphaned"
            else:
                try:
                    ended = await self.launcher.stop(subject.sandbox_id)
                except UnavailableError as error:
                    raise SandboxUnavailableError(str(error)) from None
                reason = (ended.reason if ended else None) or "orphaned"
            await audit.record(
                connection,
                self._entry("sandbox.stopped", subject, identifier, reason, kind),
                clock=self.clock,
            )
        return reason

    def _entry(
        self,
        event: str,
        subject: Subject,
        identifier: uuid.UUID,
        reason: str | None,
        kind: str = "task",
    ) -> Entry:
        details: dict[str, object] = {"kind": kind, "sandbox_id": identifier}
        if reason is not None:
            details["reason"] = reason
        return Entry(
            event=event,
            actor=Actor.system(),
            auth=Auth.service(),
            workspace_id=subject.workspace_id,
            object_type={"parser": "upload", "code": "recipe"}.get(kind, "task"),
            object_id=subject.object_id,
            on_behalf_of=subject.user_id,
            details=details,
        )

    @staticmethod
    def _outcome_of_parser(found: LauncherStatus | None, reason: str) -> None:
        """Refuse what is not a parser that finished: a limit, a loss, a crash. A parser that
        ends well has written its report, which says whether the file was good."""
        if reason in ("time_limit", "resource_limit") or (found is not None and found.oom_killed):
            raise TaskLimitError("resource_limit" if reason != "time_limit" else reason)
        if found is None or reason == "orphaned" or found.state != "exited":
            raise SandboxUnavailableError("the sandbox was lost")
        if found.exit_code != 0:
            raise TaskFailedError(found.exit_code)

    @staticmethod
    def _outcome(identifier: uuid.UUID, found: LauncherStatus | None, reason: str) -> TaskResult:
        if reason in ("time_limit", "resource_limit"):
            raise TaskLimitError(reason)
        if found is None or reason == "orphaned":
            raise SandboxUnavailableError("the sandbox was lost")
        if found.oom_killed:
            raise TaskLimitError("resource_limit")
        if found.state != "exited":
            raise SandboxUnavailableError("the task did not finish")
        if found.exit_code != 0:
            raise TaskFailedError(found.exit_code)
        try:
            printed = json.loads((found.output or "").splitlines()[-1])
            result, context = str(printed["result"]), dict(printed.get("context") or {})
        except IndexError, ValueError, KeyError, TypeError:
            raise TaskFailedError(found.exit_code) from None
        return TaskResult(identifier, result, {str(k): str(v) for k, v in context.items()})


class ParserRunner:
    """The prepare module's `Runner`, over the sandboxes: a limit, a loss or a crash of a parser
    sandbox in the words of that module."""

    def __init__(self, sandboxes: Sandboxes) -> None:
        self.sandboxes = sandboxes

    async def run(
        self,
        database: Database,
        *,
        user_id: uuid.UUID,
        workspace_id: uuid.UUID,
        upload_id: uuid.UUID,
        identifier: uuid.UUID,
        job: str,
    ) -> None:
        try:
            await self.sandboxes.run_parser(
                database,
                user_id=user_id,
                workspace_id=workspace_id,
                upload_id=upload_id,
                identifier=identifier,
                job=job,
            )
        except TaskLimitError:
            raise prepare.ParserLimitError() from None
        except TaskFailedError:
            raise prepare.ParserCrashedError() from None
        except SandboxError:
            raise prepare.ParserUnavailableError() from None


class CodeSandbox:
    """The prepare module's `CodeRunner`, over the sandboxes."""

    def __init__(self, sandboxes: Sandboxes) -> None:
        self.sandboxes = sandboxes

    async def run(
        self,
        database: Database,
        *,
        user_id: uuid.UUID,
        workspace_id: uuid.UUID,
        recipe_id: uuid.UUID,
        identifier: uuid.UUID,
    ) -> None:
        try:
            await self.sandboxes.run_code(
                database,
                user_id=user_id,
                workspace_id=workspace_id,
                recipe_id=recipe_id,
                identifier=identifier,
            )
        except TaskLimitError:
            raise prepare.CodeLimitError() from None
        except TaskFailedError:
            raise prepare.CodeCrashedError() from None
        except SandboxError:
            raise prepare.CodeUnavailableError() from None
