# SPDX-License-Identifier: AGPL-3.0-or-later
"""The sandbox agent, skeleton (WP-M1-23): runs the one built-in task and prints its result as a
JSON line. The task kind end to end, with the token and the listener, is WP-M1-43."""

import json
import sys


def ping() -> str:
    return "pong"


def main() -> int:
    print(json.dumps({"result": ping()}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
