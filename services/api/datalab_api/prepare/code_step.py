# SPDX-License-Identifier: AGPL-3.0-or-later
"""A Python step of a recipe in a task sandbox (sandbox.md, "Data access from a sandbox";
WP-M2-09; FR-PREP-047, NFR-SEC-009).

The query service has written the secured input as Parquet; here it is hard-linked, with the code
and the parameters, into a folder the sandbox reads (read-only), and an empty folder is prepared
for what it writes. The sandbox has no network and no token. When it has ended, its report is read
as bounded data and the file it wrote is only checked to be a regular file; the query service checks
it as a table. Both folders are removed after the result has been taken. Parquet is never opened
here.
"""

import asyncio
import contextlib
import json
import os
import stat
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import Final, Protocol

from datalab_common import layout
from datalab_common.database import Database
from datalab_common.logs import get_logger
from datalab_common.storage import LocalStorage, ObjectNotFoundError
from datalab_query.planner.materialise import CodeStepError

log = get_logger(__name__)
MAX_REPORT_BYTES: Final = 4096
REPORT: Final = "report.json"
RESULT: Final = "result.parquet"
MAX_CODE_BYTES: Final = 400_000
MAX_PARAMETERS_BYTES: Final = 1_000_000


class CodeLimitError(Exception):
    """The sandbox was stopped at one of its limits (memory, time)."""


class CodeUnavailableError(Exception):
    """No sandbox could be started, reached or stopped."""


class CodeCrashedError(Exception):
    """The sandbox ended with an error and no report."""


class CodeRunner(Protocol):
    """Starts a code sandbox for a recipe, waits for it and stops it: the sandbox module's
    side."""

    async def run(
        self,
        database: Database,
        *,
        user_id: uuid.UUID,
        workspace_id: uuid.UUID,
        recipe_id: uuid.UUID,
        identifier: uuid.UUID,
    ) -> None:
        """Raises CodeLimitError, CodeUnavailableError or CodeCrashedError."""
        ...


def _folder(workspace_id: uuid.UUID, recipe_id: uuid.UUID, role: str, sandbox: str) -> str:
    return layout.code_run(workspace_id, recipe_id, role, sandbox)


def _report(path: Path) -> dict[str, object] | None:
    try:
        with path.open("rb") as handle:
            raw = handle.read(MAX_REPORT_BYTES + 1)
        found = json.loads(raw) if len(raw) <= MAX_REPORT_BYTES else None
    except OSError, ValueError:
        return None
    return found if isinstance(found, dict) else None


class SandboxedPython:
    """The `SandboxRunner` of the query service's cut, over a code sandbox."""

    def __init__(
        self,
        database: Database,
        storage: LocalStorage,
        runner: CodeRunner,
        *,
        user_id: uuid.UUID,
        workspace_id: uuid.UUID,
        recipe_id: uuid.UUID,
    ) -> None:
        self.database = database
        self.storage = storage
        self.runner = runner
        self.user_id = user_id
        self.workspace_id = workspace_id
        self.recipe_id = recipe_id
        self._sandboxes: dict[Path, str] = {}

    async def run(self, *, input_file: Path, code: str, parameters: Mapping[str, object]) -> Path:
        text, document = code.encode(), json.dumps(dict(parameters)).encode()
        if len(text) > MAX_CODE_BYTES or len(document) > MAX_PARAMETERS_BYTES:
            raise CodeStepError("python_failed")
        identifier = uuid.uuid4()
        sandbox = identifier.hex
        await asyncio.to_thread(self._prepare, input_file, text, document, sandbox)
        try:
            await self.runner.run(
                self.database,
                user_id=self.user_id,
                workspace_id=self.workspace_id,
                recipe_id=self.recipe_id,
                identifier=identifier,
            )
            result = await asyncio.to_thread(self._result, sandbox)
        except CodeLimitError:
            await self._finish(sandbox)
            raise CodeStepError("python_limit") from None
        except CodeUnavailableError:
            await self._finish(sandbox)
            raise CodeStepError("python_unavailable") from None
        except CodeCrashedError:
            await self._finish(sandbox)
            log.warning("prepare.code_crashed", "The code sandbox ended with an error")
            raise CodeStepError("python_failed") from None
        except BaseException:
            await self._finish(sandbox)
            raise
        self._sandboxes[result] = sandbox
        return result

    async def release(self, result: Path) -> None:
        sandbox = self._sandboxes.pop(result, None)
        if sandbox is not None:
            await self._finish(sandbox)

    def _prepare(self, input_file: Path, code: bytes, parameters: bytes, sandbox: str) -> None:
        staging = self.storage.new_staging()
        os.link(input_file, staging / "input.parquet", follow_symlinks=False)
        (staging / "code.py").write_bytes(code)
        (staging / "params.json").write_bytes(parameters)
        for name in ("input.parquet", "code.py", "params.json"):
            (staging / name).chmod(0o644)
        staging.chmod(0o755)
        self.storage.publish_folder(
            staging, _folder(self.workspace_id, self.recipe_id, "in", sandbox)
        )
        out = self.storage.new_staging()
        out.chmod(0o777)
        self.storage.publish_folder(out, _folder(self.workspace_id, self.recipe_id, "out", sandbox))

    def _result(self, sandbox: str) -> Path:
        """What the sandbox reported and wrote, as data: a failure is the step's."""
        folder = self.storage.local_path(_folder(self.workspace_id, self.recipe_id, "out", sandbox))
        report = _report(folder / REPORT)
        if report is None:
            raise CodeStepError("python_failed")
        if report.get("ok") is not True:
            code = report.get("code")
            line = report.get("line")
            raise CodeStepError(
                code if code in ("python_failed", "python_invalid_result") else "python_failed",
                line if isinstance(line, int) and not isinstance(line, bool) else None,
            )
        path = folder / RESULT
        try:
            regular = stat.S_ISREG(path.lstat().st_mode)
        except OSError:
            regular = False
        if not regular:
            raise CodeStepError("python_invalid_result")
        return path

    async def _finish(self, sandbox: str) -> None:
        for role in ("in", "out"):
            with contextlib.suppress(ObjectNotFoundError):
                await asyncio.to_thread(
                    self.storage.delete_folder,
                    _folder(self.workspace_id, self.recipe_id, role, sandbox),
                )
