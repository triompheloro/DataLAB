# SPDX-License-Identifier: AGPL-3.0-or-later
"""A stand-in for the launcher's client that runs the real parser, as a separate process, on the
folders the API service prepared, and can behave as a sandbox that hit a limit, crashed or wrote
something hostile. The real sandbox, which the launcher starts, is tested in
tests/security/test_parser_sandbox.py."""

import asyncio
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from datalab_api.sandbox_api.launcher import LauncherStatus, UnavailableError

from .parsing import LAUNCH, PARSER, ROOT

RUNNER = ROOT / "images" / "sandbox-agent" / "step_runner.py"


class FakeLauncher:
    def __init__(self, storage: Path) -> None:
        self.storage = storage
        self.created: list[dict[str, Any]] = []
        self.live: dict[str, LauncherStatus] = {}
        self.down = False
        self.limit: str | None = None  # "time_limit", "resource_limit"
        self.crash = False
        # Replaces the real parser: called with the output folder, writes what it wants.
        self.tamper: Callable[[Path], None] | None = None
        self.inputs_seen: list[list[str]] = []

    def folder(
        self, workspace_id: str, object_id: str, role: str, sandbox_id: str, kind: str = "parser"
    ) -> Path:
        top = "code" if kind == "code" else "uploads"
        return self.storage / top / workspace_id / object_id / f"{role}-{sandbox_id}"

    def _run_code(self, workspace_id: str, object_id: str, sandbox_id: str) -> int:
        """The real Python step runner, as a separate process, on the folders of the run."""
        inputs = self.folder(workspace_id, object_id, "in", sandbox_id, "code")
        output = self.folder(workspace_id, object_id, "out", sandbox_id, "code")
        self.inputs_seen.append(sorted(p.name for p in inputs.iterdir()))
        if self.tamper is not None:
            self.tamper(output)
            return 0
        done = subprocess.run(  # noqa: S603 - the repository's own runner, fixed arguments
            [sys.executable, "-I", str(RUNNER)],
            env={
                "DL_STEP_INPUT": str(inputs),
                "DL_STEP_OUTPUT": str(output),
                "PATH": os.environ.get("PATH", ""),
            },
            capture_output=True,
            timeout=240,
            check=False,
        )
        return done.returncode

    def _run(self, workspace_id: str, object_id: str, sandbox_id: str, job: str) -> int:
        inputs = self.folder(workspace_id, object_id, "in", sandbox_id)
        output = self.folder(workspace_id, object_id, "out", sandbox_id)
        self.inputs_seen.append(sorted(p.name for p in inputs.iterdir()))
        if self.tamper is not None:
            self.tamper(output)
            return 0
        done = subprocess.run(  # noqa: S603 - the repository's own parser, fixed arguments
            [sys.executable, "-I", "-c", LAUNCH, str(PARSER)],
            env={
                "DL_PARSE_INPUT": str(inputs / "original"),
                "DL_PARSE_OUTPUT": str(output),
                "DL_PARSE_JOB": job,
                "PATH": os.environ.get("PATH", ""),
            },
            capture_output=True,
            timeout=240,
            check=False,
        )
        return done.returncode

    async def create(
        self,
        *,
        sandbox_id: str,
        workspace_id: str,
        user_id: str,
        object_id: str,
        image: str,
        token: str | None,
        seconds: int,
        kind: str = "task",
        job: str | None = None,
    ) -> LauncherStatus:
        if self.down:
            raise UnavailableError("the launcher cannot be reached")
        self.created.append(
            {
                "sandbox_id": sandbox_id,
                "kind": kind,
                "token": token,
                "job": job,
                "image": image,
                "seconds": seconds,
            }
        )
        code = 137 if self.limit == "resource_limit" else 0
        if self.limit is None and kind == "code":
            code = await asyncio.to_thread(self._run_code, workspace_id, object_id, sandbox_id)
        elif self.limit is None and job is not None:
            code = await asyncio.to_thread(self._run, workspace_id, object_id, sandbox_id, job)
        if self.crash:
            code = 1
        found = LauncherStatus(
            sandbox_id=sandbox_id,
            kind=kind,
            state="exited",
            workspace_id=workspace_id,
            user_id=user_id,
            object_id=object_id,
            exit_code=code,
            oom_killed=self.limit == "resource_limit",
        )
        self.live[sandbox_id] = found
        return found

    async def status(self, sandbox_id: str) -> LauncherStatus | None:
        return self.live.get(sandbox_id)

    async def stop(self, sandbox_id: str) -> LauncherStatus | None:
        found = self.live.pop(sandbox_id, None)
        if found is None:
            return None
        reason = self.limit if self.limit in ("time_limit", "resource_limit") else "requested"
        return found.model_copy(update={"state": "stopped", "reason": reason})

    async def close(self) -> None:
        return None
