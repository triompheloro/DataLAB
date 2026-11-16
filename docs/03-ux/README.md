# User experience

This folder defines how DataLab is organised on screen and how each screen behaves. It implements
the requirements in [`docs/01-requirements`](../01-requirements/README.md) and uses the vocabulary of
the [glossary](../00-vision/glossary.md).

## Documents

| Document | Content |
|---|---|
| [information-architecture.md](information-architecture.md) | Site map, URL scheme, application shell, the shared editor frame |
| [user-flows.md](user-flows.md) | Step-by-step flows and state diagrams for the main tasks |
| [design-system.md](design-system.md) | Design tokens, typography, components, states, accessibility rules |
| [screens-shell.md](screens-shell.md) | Sign-in, home, workspace browser, search, sharing (`SCR-SHELL`) |
| [screens-prepare-model.md](screens-prepare-model.md) | Connections, recipe editor, dataset page, data model (`SCR-PREP`, `SCR-MODEL`) |
| [screens-sheets-dashboards.md](screens-sheets-dashboards.md) | Sheets and dashboards (`SCR-SHEET`, `SCR-DASH`) |
| [screens-notebooks-ml.md](screens-notebooks-ml.md) | Notebooks and machine learning (`SCR-NB`, `SCR-ML`) |
| [screens-admin.md](screens-admin.md) | Members, permissions, row-level security, jobs, audit, platform (`SCR-ADM`) |
| [wireframes/index.html](wireframes/index.html) | Clickable low-fidelity wireframes of the key screens. Open the file in a browser. |

## Decisions

| Topic | Decision |
|---|---|
| Navigation | Workspace-centred: the user enters a workspace and sees all its objects, of every type, in folders |
| Visual identity | Sober and professional: neutral surfaces, one accent colour (blue), light and dark themes |
| Density | Compact by default, with a "comfortable" setting per user |

## Conventions

- **Screen identifier:** `SCR-<AREA>-nn`. Work packages and end-to-end tests cite these identifiers.
- **Wireframes in the screen documents** are text drawings. They fix the regions of a screen and
  their relative position, not pixel sizes. Sizes, colours and spacing come from the design system.
- **Every screen specification lists:** purpose, layout, behaviour, states (empty, loading, error,
  no permission) and the requirements it covers.
- **If a wireframe and a requirement disagree, the requirement wins** and the wireframe is corrected.

## Rules that apply to every screen

1. Every state is designed: empty (with the next action offered), loading (skeleton, not a blank
   page), error (message, cause, action, reference code — `NFR-REL-007`), no permission.
2. Every action is reachable by keyboard and has a visible focus (`FR-NAV-008`, `NFR-USE-002`).
3. No text is hard-coded; every label has a translation key (`NFR-USE-004`).
4. Colour is never the only carrier of meaning: status also has an icon or a label.
5. Operations longer than 1 s show progress; longer than 10 s can be cancelled (`NFR-USE-007`).
6. Destructive actions are confirmed or undoable (`NFR-USE-006`).
