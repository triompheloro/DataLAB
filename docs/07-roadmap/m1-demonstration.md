# Demonstration script of milestone M1

Played by hand by the project owner on a fresh installation, with two browsers (or one browser and
a private window) and a terminal on the server. Each step says what to do and what must be seen;
a step that does not show what is written is a defect, to be reported with its number. The
milestone's automatic checks are in [m1-report.md](m1-report.md); this script is what the owner
checks with their own eyes ([definition-of-done.md](../06-quality/definition-of-done.md),
"Milestone").

Time needed: about 45 minutes. Requirements: a Linux machine with Docker Engine and the Compose
plugin, ports 443 and 80 free, the release's `datalab` tool (or this repository).

## 1. Install with one command (US-011, `NFR-OPS-001`)

| # | Do | See |
|---|---|---|
| 1.1 | `./datalab install --hostname <name of the machine>`; note the time | The command ends by itself in under 15 minutes (the images are already built), prints `DataLab is running: https://<name>/` and a setup code of the form `ABCD-EFGH-…` |
| 1.2 | `./datalab status` | Every service healthy: gateway, api, sync, keycloak, postgres, valkey, launcher; the migration exited with 0 |
| 1.3 | `./datalab doctor` | No error; the warnings, if any, are explained |
| 1.4 | Run `./datalab install --hostname <same name>` again | The existing secrets are kept (`Secrets: kept from the existing installation.`); nothing breaks |

## 2. The first administrator (`NFR-SEC-035`, `FR-WS-001`)

| # | Do | See |
|---|---|---|
| 2.1 | Open the address in a browser; accept the installation's own certificate | A page "Create the first administrator", asking for the setup code, an email, names and a password twice. No sign-in form |
| 2.2 | Give a wrong setup code | The account is not created; the page says the code is not the one the installer printed |
| 2.3 | Give a password of 6 characters, then a correct one with the right code | The short one is refused with the minimum length (12); the correct one signs you in on the application shell |
| 2.4 | Open the address in a private window | The sign-in form, not the setup page |

## 3. The application shell (`FR-NAV-006`, `-007`, `-008`, `NFR-USE-004`)

| # | Do | See |
|---|---|---|
| 3.1 | In the user menu, open Settings; switch the theme to dark, then the language to French | The whole page changes at once, no flash of the other theme; every text is French; then switch back |
| 3.2 | Press `?` | The list of keyboard shortcuts |
| 3.3 | With the keyboard alone (Tab, Enter, arrows, Escape) go to the side bar, to the main area and open a menu | The focus is always visible; Escape closes what Enter opened |
| 3.4 | Look at the browser's network tool while using the application | Every request goes to the installation's own address; none to another host |

## 4. Workspaces, folders and the catalogue (`FR-WS-020`…`-024`, `FR-NAV-001`…`-005`, `FR-VER-004`)

| # | Do | See |
|---|---|---|
| 4.1 | New workspace "Demonstration" | You land in it, as its administrator, on an empty folder |
| 4.2 | Create the folders "Reports" and "Archive"; move "Reports" into "Archive" with the Move dialog (pointer, then keyboard) | The tree and the breadcrumb follow; the other browser tab, if open, updates without a reload |
| 4.3 | Delete "Reports"; open the recycle bin in the workspace settings; restore it | It is back in "Archive" |
| 4.4 | Search for "arch" from the home page | "Archive" is found; nothing from another workspace |

## 5. People, roles and sharing (`FR-WS-020`…`-023`, `-030`…`-032`, `FR-WS-021`)

| # | Do | See |
|---|---|---|
| 5.1 | Administration, Users: invite "Edda" and "Victor" | A temporary password for each, shown once |
| 5.2 | In the second browser, sign in as Edda with her temporary password | The identity server makes her choose a password of her own; she then reaches the application, and sees no administration link |
| 5.3 | Workspace settings, Members: add Edda as Editor and Victor as Viewer | They appear in the table with their roles |
| 5.4 | Share the folder "Archive" with Victor at "Can edit" | In his window he can create in "Archive" and nowhere else |
| 5.5 | As Edda, open `/admin/users` | "Page not found" |
| 5.6 | As the administrator, deactivate Victor | His open page says the session has ended at once; he cannot sign in again |

## 6. Personal tokens and rate limits (`FR-WS-007`, `NFR-SEC-003`)

| # | Do | See |
|---|---|---|
| 6.1 | Settings, API tokens: create a token with the read scope; copy it | The value is shown once; the list shows only its name, scope and dates |
| 6.2 | `curl --cacert <authority file> -H "Authorization: Bearer <token>" https://<name>/api/v1/me` | Your own account |
| 6.3 | The same call with `-X PATCH -H "Content-Type: application/json" -d '{"theme":"dark"}'` | Refused: a read token cannot change anything |
| 6.4 | Revoke the token and repeat 6.2 | Refused |

## 7. Simultaneous editing and history (`FR-COLLAB-001`…`-006`, `FR-VER-001`…`-004`)

M1 has no document type a user can create from a screen (sheets, notebooks and dashboards come
with later milestones). The editor frame is shown on the test-only `scratch` kind, which only an
installation built with `DL_TEST_KINDS=scratch` serves. Reinstall for this section only, on a
machine used for demonstrations: `DL_TEST_KINDS=scratch ./datalab install --hostname <name>`.

| # | Do | See |
|---|---|---|
| 7.1 | With a new personal token that has the Read and Write scopes (as in 6.1), create a document: `curl --cacert <authority file> -X POST -H "Authorization: Bearer <token>" -H "Content-Type: application/json" -d '{"kind":"scratch","name":"Plan","workspace_id":"<workspace id>"}' https://<name>/api/v1/documents`; open `https://<name>/w/<workspace id>/sheets/<id>` in both browsers (Edda has edit access) | The editor frame opens; each browser sees the other's presence |
| 7.2 | Type in both at the same time; reload one | Both texts are there, identical on both sides |
| 7.3 | Put one browser offline (developer tools, Network, Offline), type, go back online | The frame says it is offline and keeps the changes; on reconnection they merge with the other browser's |
| 7.4 | Publish a version; change the text; open the history panel; restore the first version | The history lists the versions with their authors; the restore adds a version, it does not erase one |

## 8. User code is isolated (`NFR-SEC-020`, `-021`)

No M1 screen runs user code; the isolation is shown by its test suite.

| # | Do | See |
|---|---|---|
| 8.1 | In the repository, `just test-sandbox-escape` | The 13 checks of the hardening checklist pass; the run says which runtime it used (development mode is announced with its warning) |
| 8.2 | With gVisor installed, `DL_ESCAPE_RUNTIME=gvisor just test-sandbox-escape` | Expected: the same checks pass under `runsc` and the run fails if `runsc` is missing. Today 12 of 19 checks fail under `runsc` (D-2, #237) |

## 9. Audit and secrets (`FR-WS-050`…`-052`, `NFR-SEC-002`)

| # | Do | See |
|---|---|---|
| 9.1 | `./datalab doctor --verify-audit` | The chain and its checkpoints are intact; an `audit.verified` entry is recorded |
| 9.2 | `./datalab rotate-key master` | The rotation runs to its end; sign in again in a browser to see that nothing was lost; `./datalab rotate-key master --confirm` after a backup removes the old key |
| 9.3 | `./datalab logs api` and search for the temporary password of 5.1 and for the token of 6.1 | Neither appears |

## Result

Record the date, the person, and for each step OK or the defect number, in the acceptance section
of [m1-report.md](m1-report.md).
