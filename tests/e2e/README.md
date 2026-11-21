# End-to-end tests

Playwright tests against a full DataLab stack installed by the operator tool (WP-M1-16; #85,
decision 13). One file per user story (`US-001-….spec.ts`); `shell.spec.ts` is the smoke test of
the application shell that every story relies on.

## How a run works

1. `tests/e2e/stack.py up` installs DataLab under the Compose project `datalab-e2e`, on
   `https://localhost` (ports 443 and 80), and writes `target/e2e/stack.json`. A stack that is
   already up is reused.
2. Playwright runs in the pinned Playwright image on the host's network, so that every machine
   renders the same way. Its global set-up creates the first administrator once per stack,
   through the setup-code page, and keeps the account in `target/e2e/admin.json`.
3. The stack is removed with its volumes, unless `DL_E2E_KEEP=1` is set.

Docker Engine with the Compose plugin is needed, and ports 443 and 80 must be free: the stack
tests of `tests/security` and `tests/operations` use the same ports and must not run at the same
time.

## Commands

| Command | Does |
|---|---|
| `just test-e2e` | Installs the stack, runs every story, removes the stack |
| `DL_E2E_KEEP=1 just test-e2e shell` | Runs one file (any part of its name) and keeps the stack for the next run |
| `DL_E2E_KEEP=1 just test-e2e "shell -g keyboard"` | Runs one test of a file by its title |
| `uv run --locked python tests/e2e/stack.py refresh` | Rebuilds the gateway of a kept stack after a change to the web application |
| `uv run --locked python tests/e2e/stack.py down` | Removes a kept stack |

Installing the stack takes about a minute and a half once the images are built; a kept stack
starts the next run at once. Traces of failed tests are kept under `target/e2e/results`
(`npx playwright show-trace <file>`).

## Writing a story

- Name the file after the story, `US-nnn-short-name.spec.ts`, and cite the requirements in the
  test titles in brackets, as the other suites do.
- Sign in with `signIn(page, administrator())` from `helpers.ts`; record requests with `watch`
  and check that nothing is loaded from another origin.
- Leave the data as the next story expects it: put preferences back with `resetPreferences`.
