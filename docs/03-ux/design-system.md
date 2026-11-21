# Design system

The single source for visual and interaction decisions. Screens use tokens and components from this
page and nothing else: no colour, size or font value is written directly in a screen's code.

## Principles

1. **Data first.** Surfaces are neutral; saturated colour is reserved for data, the accent and status.
2. **Compact and calm.** Much information on screen, little decoration: no gradients, no shadows
   except on floating elements, 1 px borders.
3. **Same thing, same place.** See the editor frame in
   [information-architecture.md](information-architecture.md).
4. **Accessible by construction.** WCAG 2.2 AA (`NFR-USE-002`).

## Colour tokens

Token names are fixed. Every text/background pair passes an automated contrast check (4.5:1 for
text, 3:1 for large text, icons and control borders), computed from the tokens in both themes; the
gallery of `packages/ui` publishes every measured ratio. The first measurement (WP-M1-15) darkened
`--success`, `--warning` and `--border-strong` in the light theme and lightened `--border-strong`
in the dark theme, which failed on `--bg-subtle` or `--bg-selected`. `--text-disabled` (disabled
controls) and `--border` (decorative separators) are measured but need no ratio.

| Token | Light | Dark | Use |
|---|---|---|---|
| `--bg-app` | `#F5F6F8` | `#111418` | Page background |
| `--bg-surface` | `#FFFFFF` | `#1A1E24` | Panels, cards, grid |
| `--bg-raised` | `#FFFFFF` | `#232830` | Menus, dialogs, popovers |
| `--bg-subtle` | `#EEF0F3` | `#232830` | Headers, hover, zebra rows |
| `--bg-selected` | `#E3EDFD` | `#1D3257` | Selected row, cell, item |
| `--border` | `#D5D9E0` | `#343B46` | Separators, grid lines |
| `--border-strong` | `#808895` | `#727D8A` | Input borders, focusable outlines |
| `--text` | `#1A1D21` | `#E6E9ED` | Main text |
| `--text-muted` | `#5A6370` | `#A0A9B6` | Secondary text, labels |
| `--text-disabled` | `#98A1AE` | `#5F6875` | Disabled text |
| `--accent` | `#1F5FD1` | `#6BA1FF` | Primary buttons, links, focus, selection |
| `--accent-hover` | `#184CA8` | `#8DB7FF` | Hover on accent |
| `--on-accent` | `#FFFFFF` | `#0B1220` | Text on accent |
| `--success` | `#197A48` | `#4CC38A` | Succeeded, valid |
| `--warning` | `#926100` | `#E3B341` | Stale, needs attention |
| `--danger` | `#C62828` | `#FF7B72` | Failed, destructive |
| `--info` | `#1F5FD1` | `#6BA1FF` | Running, informational |
| `--focus-ring` | `#1F5FD1` | `#6BA1FF` | 2 px outline, 2 px offset |

Status is always shown with an icon and a word as well as its colour.

### Data colours

Charts use a separate categorical palette, never the interface tokens. The default is the
Okabe–Ito palette, designed to stay distinguishable with common colour-vision deficiencies
(`FR-DASH-010`):

`#0072B2`, `#E69F00`, `#009E73`, `#D55E00`, `#56B4E9`, `#CC79A7`, `#F0E442`, `#000000`
(in dark theme the last is `#FFFFFF`).

- More than 8 categories: group the smallest into "Other" by default.
- Sequential scale: single hue from light to dark blue. Diverging scale: blue – neutral – orange.
- Presence colours for collaborators are drawn from the same palette, with the user's initials.

## Typography

Fonts are bundled with the application (no external request, `FR-WS-082`) and have open licences.

| Token | Value | Use |
|---|---|---|
| `--font-ui` | Inter, system-ui, sans-serif | Interface |
| `--font-mono` | JetBrains Mono, ui-monospace, monospace | Code, formulas, numeric grid cells |
| `--text-xs` | 11 px / 16 px | Status bar, badges |
| `--text-sm` | 12 px / 16 px | Grid cells, dense tables, labels |
| `--text-md` | 13 px / 20 px | Default interface text |
| `--text-lg` | 16 px / 24 px | Section titles |
| `--text-xl` | 20 px / 28 px | Page titles |
| Weights | 400 regular, 500 medium, 600 semibold | Headings and emphasis use 600; no other weights |

Numbers in tables and grids use tabular figures and are right-aligned. Sizes are defined in `rem`
so that the browser's text-size setting applies.

## Spacing, size and shape

| Token | Value |
|---|---|
| `--space-1` … `--space-6` | 4, 8, 12, 16, 24, 32 px |
| `--radius-sm`, `--radius-md` | 3 px (inputs, buttons), 6 px (cards, dialogs) |
| `--top-bar-height`, `--side-bar-collapsed`, `--side-bar-expanded` | 40 px, 48 px, 220 px: the application shell ([information-architecture.md](information-architecture.md#application-shell)) |
| `--line-width` | 1 px: borders and separators |
| `--shadow-float` | Menus, popovers, dialogs, dragged items only |
| `--z-…` | Fixed scale, lowest first: base, sticky, dialog, dropdown, toast. A list, menu or popover opened in a dialog sits above it |

### Density

| Element | Token | Compact (default) | Comfortable |
|---|---|---|---|
| Control height (button, input) | `--control-height` | 28 px | 36 px |
| Table and list row | `--row-height` | 28 px | 40 px |
| Grid cell (sheet) | `--cell-height` | 22 px | 28 px |
| Panel padding | `--panel-padding` | 8 px | 16 px |
| Minimum pointer target | `--target-min` | 24 × 24 px | 32 × 32 px |

Density is a user preference applied through a single attribute on the root element
(`data-density="comfortable"`), as the theme is (`data-theme="light"` or `"dark"`; without it, the
system's preference applies). Motion tokens are `--motion-fast` (120 ms) and `--motion-panel`
(200 ms).

### Breakpoints

| Name | Width | Behaviour |
|---|---|---|
| Narrow | < 768 px | Viewing only: dashboards (narrow layout), notebook reports, lists. Side bar becomes a drawer. Editors show "Open on a larger screen to edit". |
| Medium | 768 – 1279 px | Editors usable with one side panel open at a time. |
| Wide | ≥ 1280 px | Full layout (`NFR-USE-003`). |

## Icons

One icon set, [Lucide](https://lucide.dev) (ISC licence), bundled with the application. An action
or a type always has the icon of this table, in every module (`NFR-USE-005`); screens name icons
by the name in the first column (`packages/ui`, `Icon`), never by the set's own name. An action
missing here is added to the table before it is used.

| Name | Lucide icon | Use |
|---|---|---|
| `back` | `ArrowLeft` | Back to the folder or the previous page |
| `rename` | `Pencil` | Rename, edit a title |
| `comments` | `MessageSquare` | Comments |
| `history` | `History` | Version history |
| `share` | `Share2` | Share |
| `publish` | `Send` | Publish |
| `run` | `Play` | Run a step, cell or job |
| `run-all` | `FastForward` | Run all |
| `stop` | `Square` | Stop a run |
| `cancel` | `Ban` | Cancel a running operation |
| `new` | `Plus` | New, add |
| `delete` | `Trash2` | Delete, move to the recycle bin |
| `undo` | `Undo2` | Undo |
| `redo` | `Redo2` | Redo |
| `search` | `Search` | Search |
| `help` | `CircleHelp` | Help, keyboard shortcuts |
| `notifications` | `Bell` | Notifications |
| `settings` | `SlidersHorizontal` | User settings, properties |
| `administration` | `Settings` | Platform administration |
| `close` | `X` | Close a dialog, panel, toast or tab; remove |
| `more` | `Ellipsis` | More actions (the `⋯` menu) |
| `menu` | `ChevronDown` | Open the menu of a split or menu button, a select |
| `expand` | `ChevronRight` | Expand a tree item or a section |
| `collapse` | `ChevronDown` | Collapse a tree item or a section |
| `previous` | `ChevronLeft` | Previous |
| `next` | `ChevronRight` | Next |
| `filter` | `Funnel` | Filter |
| `sort-ascending` | `ArrowUpNarrowWide` | Sort ascending |
| `sort-descending` | `ArrowDownWideNarrow` | Sort descending |
| `drag` | `GripVertical` | Drag handle |
| `copy` | `Copy` | Copy |
| `cut` | `Scissors` | Cut |
| `paste` | `ClipboardPaste` | Paste |
| `download` | `Download` | Download, export |
| `upload` | `Upload` | Upload a file |
| `move` | `FolderInput` | Move to a folder |
| `favourite` | `Star` | Favourite |
| `home` | `House` | Home |
| `jobs` | `Timer` | Jobs |
| `lock` | `Lock` | Restricted, row-level security applies |
| `refresh` | `RefreshCw` | Refresh |
| `code` | `Code` | Code, the code position of the form / code switch |
| `mention` | `AtSign` | Mention a person |
| `resolve` | `CheckCheck` | Resolve a comment thread |
| `theme-light` | `Sun` | Light theme |
| `theme-dark` | `Moon` | Dark theme |
| `sign-out` | `LogOut` | Sign out |
| `side-bar` | `PanelLeft` | Show or hide the side bar or the left panel |
| `right-panel` | `PanelRight` | Show or hide the right panel |
| `external` | `ExternalLink` | Opens outside the page |
| `show` | `Eye` | Show |
| `hide` | `EyeOff` | Hide |
| `check` | `Check` | Checked (checkbox, selected option) |
| `indeterminate` | `Minus` | Partly checked |
| `info` | `Info` | Information |
| `warning` | `TriangleAlert` | Warning |
| `error` | `CircleAlert` | Error |
| `success` | `CircleCheck` | Success |
| `status-draft` | `FilePen` | Status: Draft |
| `status-published` | `Globe` | Status: Published |
| `status-running` | `LoaderCircle` | Status: Running |
| `status-queued` | `Clock` | Status: Queued |
| `status-succeeded` | `CircleCheck` | Status: Succeeded |
| `status-failed` | `CircleX` | Status: Failed |
| `status-stale` | `Hourglass` | Status: Stale |
| `status-stopped` | `CircleStop` | Status: Stopped |
| `plug` | `Plug` | Object type: connection |
| `list-steps` | `ListOrdered` | Object type: recipe |
| `table` | `Table` | Object type: dataset |
| `diagram` | `Network` | Object type: data model |
| `grid` | `Grid3x3` | Object type: sheet |
| `chart` | `ChartColumn` | Object type: dashboard |
| `notebook` | `NotebookPen` | Object type: notebook |
| `flask` | `FlaskConical` | Object type: experiment |
| `cube` | `Box` | Object type: registered model |
| `folder` | `Folder` | Folder |
| `type-text` | `Type` | Column type: text |
| `type-number` | `Hash` | Column type: number |
| `type-date` | `Calendar` | Column type: date and time |
| `type-boolean` | `ToggleLeft` | Column type: boolean |
| `measure` | `Sigma` | Measure |

## Components

Each component is specified with its variants and states. All have: default, hover, focus-visible,
active, disabled; inputs also have invalid and read-only.

| Component | Variants and rules |
|---|---|
| Button | `primary` (one per view at most), `secondary`, `ghost`, `danger`; with icon; icon-only (requires an accessible name and tooltip); loading state keeps its width |
| Split button / menu button | Primary action plus menu (for example `New ▾`) |
| Input | Text, number, password, search; with prefix/suffix; inline validation message below |
| Select / combobox | Single, multiple, searchable; column pickers show the column type icon |
| Expression input | Single-line and expanding editor for `FR-EXPR` with completion, signature help, language picker (Excel-like / Python / SQL) |
| Code editor | Syntax highlighting, completion, inline errors, read-only mode (`FR-CODE-009`). Highlighting uses only contrast-checked text tokens: `accent` keywords, `success` strings, `info` numbers and booleans, `warning` function names, `text-muted` comments; it carries no meaning the text does not. Errors are underlined and also listed under the editor with their line and column. Tab leaves the editor |
| Form / code switch | Three positions; see information architecture |
| Checkbox, radio, toggle | Toggle only for settings that apply immediately |
| Segmented control | 2 to 4 exclusive options |
| Tabs | Page-level and panel-level |
| Data grid | Virtualised rows and columns, sticky header, column resize, reorder, sort, filter, type icon, profile bar under header (`FR-PREP-025`), cell selection, keyboard navigation, copy |
| Tree / list | Folders, steps, fields; drag and drop with a keyboard alternative (cut/paste or move menu) |
| Step item | Number, icon, name, summary, status icon, menu; draggable; states: selected, disabled, failed, not evaluated |
| Field pill | A column or measure placed in a role; shows type icon, aggregation, remove; draggable |
| Card | Container for a visual, a cell or a summary |
| Dialog | Modal with title, body, actions at bottom right (primary rightmost); closes on Escape; focus trapped and restored |
| Side panel | Collapsible, resizable; remembers width |
| Popover, tooltip, menu | Tooltip for labels only, never for essential information |
| Toast | Result of a background action, with `Undo` where possible; disappears after 6 s unless it holds an action; errors stay until dismissed |
| Banner | Persistent state of the page (offline, read-only, unpublished changes) |
| Badge / status chip | Icon, word and colour: `Draft`, `Published`, `Running`, `Queued`, `Succeeded`, `Failed`, `Stale`, `Stopped` |
| Avatar / presence | Initials, colour, tooltip with name; up to 4 shown then `+n` |
| Progress | Determinate bar when the total is known, otherwise indeterminate; with cancel |
| Skeleton | Placeholder shaped like the content while loading |
| Empty state | One sentence saying what belongs here and one primary action |
| Chart | Shared by dashboards, sheets, notebooks and machine learning pages |
| Comment thread | Anchor marker, thread panel, mention picker, resolve |

## Interaction rules

| Topic | Rule |
|---|---|
| Selection | Click selects; Ctrl/Cmd-click adds; Shift-click extends; Escape clears |
| Context menu | Right-click and the `⋯` button open the same menu; every menu action is also reachable from the keyboard |
| Drag and drop | Always has a non-drag alternative; valid targets are highlighted during the drag |
| Undo | Ctrl/Cmd+Z and Ctrl/Cmd+Shift+Z in every editor; own changes only (`FR-COLLAB-005`) |
| Command palette | Ctrl/Cmd+K: search objects and run any command of the current screen |
| Shortcuts | Listed in a panel opened with `?`; follow Excel in sheets and Jupyter in notebooks where they exist |
| Confirmation | Only for destructive actions that cannot be undone; the confirm button names the action ("Delete dataset"), never "OK" |
| Loading | Under 300 ms: nothing. 300 ms – 1 s: skeleton or spinner in place. Over 1 s: progress with text. Over 10 s: cancel |
| Errors | Shown where the problem is (field, step, cell, visual); message, cause, action, reference code |
| Motion | 120 ms for hover and focus, 200 ms for panels; none when the user prefers reduced motion |

## Writing

- Sentence case everywhere. Labels are verbs for actions ("Publish"), nouns for places ("Jobs").
- Use glossary terms only. Never "table" for a dataset, "query" for a recipe, "report" for a dashboard.
- Error messages say what happened and what to do, without blaming the user and without codes
  alone: "The database refused the connection: password authentication failed. Check the password
  in the connection settings."
- Numbers and dates follow the user's regional setting; relative times ("2 h ago") have the exact
  time in a tooltip.

## Accessibility checklist per screen

- All functions available with the keyboard, in a logical focus order, with a visible focus ring.
- Landmarks and headings structure the page; one `h1` per screen.
- Every control has an accessible name; icon-only buttons have a label.
- The grid, tree, tabs, menu and dialog follow the WAI-ARIA authoring patterns.
- Live changes (toasts, job status, collaborator edits) are announced politely to screen readers.
- Charts have a text summary and a "show as table" action (`FR-DASH-024`).
- Text can be zoomed to 200% without loss of content.
- Automated accessibility tests run on every screen in continuous integration.
