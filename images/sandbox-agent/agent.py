# SPDX-License-Identifier: AGPL-3.0-or-later
"""The sandbox agent: runs the one built-in task and prints its result as a JSON line.

With a sandbox token and the listener's address in its environment (`DL_SANDBOX_TOKEN`,
`DL_SANDBOX_URL`, set by the launcher), the task also asks the listener who it runs for
(`GET /sandbox/v1/context`) and returns the answer: that is the task kind end to end (WP-M1-43).
Without them, as in the parser image's neighbours and in tests, it only answers.
"""

import json
import os
import sys
import urllib.request


def ping() -> str:
    return "pong"


def context() -> dict[str, str] | None:
    """What the listener says of this sandbox, or None when it was given no credential."""
    token, url = os.environ.get("DL_SANDBOX_TOKEN"), os.environ.get("DL_SANDBOX_URL")
    if not token or not url:
        return None
    request = urllib.request.Request(  # noqa: S310 - the launcher's own http address
        f"{url}/sandbox/v1/context", headers={"Authorization": f"Bearer {token}"}
    )
    with urllib.request.urlopen(request, timeout=10) as answer:  # noqa: S310
        found: dict[str, str] = json.load(answer)
        return found


def main() -> int:
    if os.environ.get("DL_TASK") == "code_step":
        # The Python step of a recipe (WP-M2-09): the template selects it, never the user.
        import importlib.util

        # `python -I` leaves the script's folder off the search path: load the sibling by path.
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "step_runner.py")
        spec = importlib.util.spec_from_file_location("step_runner", path)
        assert spec is not None and spec.loader is not None  # noqa: S101
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return int(module.main())
    result: dict[str, object] = {"result": ping()}
    try:
        found = context()
    except OSError, ValueError:
        # Never the token or the address: the caller is told only that the listener failed.
        print("the sandbox listener did not answer", file=sys.stderr)
        return 1
    if found is not None:
        result["context"] = found
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
