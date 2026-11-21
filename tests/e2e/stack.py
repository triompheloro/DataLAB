# SPDX-License-Identifier: AGPL-3.0-or-later
"""The stack of the end-to-end tests (WP-M1-16, criterion 8; #85, decision 13).

Usage: stack.py up | refresh | down. `up` installs DataLab with the operator tool, as an
operator would, under its own Compose project, and writes target/e2e/stack.json: the address and
the setup code of the first administrator, which the tests' global set-up uses once. A stack
already up is reused, so that one story can be run again quickly; `refresh` rebuilds the
gateway, which serves the web application, after a change to it; `down` removes the stack with
its volumes.
"""

import json
import re
import sys
from pathlib import Path
from typing import Final

from datalab_common.testing_stack import HOSTNAME, STACK_SIGN_IN_LIMIT, Stack

ROOT: Final = Path(__file__).resolve().parents[2]
STATE: Final = ROOT / "target/e2e"
PROJECT: Final = "datalab-e2e"


def stack() -> Stack:
    return Stack(root=ROOT, env_file=STATE / "datalab.env", project=PROJECT)


def running(installed: Stack) -> bool:
    return (STATE / "stack.json").exists() and any(
        container.get("Service") == "gateway" and container.get("State") == "running"
        for container in installed.containers()
    )


def up() -> int:
    installed = stack()
    if running(installed):
        print(f"The end-to-end stack is already up: {STATE / 'stack.json'}")
        return 0
    STATE.mkdir(parents=True, exist_ok=True)
    (STATE / "stack.json").unlink(missing_ok=True)
    result = installed.tool("install", "--hostname", HOSTNAME, check=False)
    if result.returncode != 0:
        print(result.stdout, result.stderr, sep="\n", file=sys.stderr)
        return 1
    found = re.search(r"setup code ([A-Z2-7]{4}(?:-[A-Z2-7]{4})+)", result.stdout)
    if found is None:
        print("The installer printed no setup code.", file=sys.stderr)
        return 1
    # The tests sign in far more often than a person does (as the stack tests do).
    with installed.env_file.open("a", encoding="utf-8") as configuration:
        configuration.write(f"\nDL_RATE_LIMIT_SIGN_IN={STACK_SIGN_IN_LIMIT}\n")
    installed.compose("up", "--detach", "--wait", "api")
    state = {"origin": f"https://{HOSTNAME}", "setupCode": found.group(1)}
    (STATE / "stack.json").write_text(json.dumps(state), encoding="utf-8")
    print(f"The end-to-end stack is up: {state['origin']}")
    return 0


def refresh() -> int:
    installed = stack()
    if not running(installed):
        print("No end-to-end stack is up: run `stack.py up` first.", file=sys.stderr)
        return 1
    installed.compose("build", "gateway")
    installed.compose("up", "--detach", "--wait", "--force-recreate", "--no-deps", "gateway")
    return 0


def down() -> int:
    stack().compose("down", "--volumes", "--remove-orphans", check=False)
    for name in ("stack.json", "admin.json"):
        (STATE / name).unlink(missing_ok=True)
    return 0


def main(argv: list[str]) -> int:
    commands = {"up": up, "refresh": refresh, "down": down}
    command = commands.get(argv[1] if len(argv) > 1 else "")
    if command is None:
        print(__doc__, file=sys.stderr)
        return 2
    return command()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
