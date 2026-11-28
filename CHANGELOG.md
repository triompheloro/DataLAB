# Changelog

All notable changes to DataLab are recorded here, in the
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) format. Versions follow
[semantic versioning](https://semver.org).

## [Unreleased]

### Added

- Repository layout, pinned toolchains for Python, TypeScript and Rust, and the `just` commands
  `setup`, `fmt`, `lint`, `test`, `build`, `check` and `dev` (WP-M1-01).
- The API for workspaces, members, roles and workspace secrets (names and dates only), and for
  users and groups: the directory, attributes, deactivation that ends sessions and tokens,
  reassignment, local groups, and invitations to the bundled identity server with a temporary
  password shown once. A generated OpenAPI description and TypeScript client (WP-M1-12).
- Operators: the identity server's folder and the API's folder hold a new secret,
  `admin_client_secret`, of the API's administration client `datalab-admin` (WP-M1-12).
- The catalogue API: folders, the common part of every object, direct grants on objects and
  folders, the recycle bin with restore and purge, global search, and the home page's recent
  objects and favourites (WP-M1-13).
- Operators: `DL_RECYCLE_BIN_DAYS` sets how long a deleted object stays in its recycle bin
  (30 days by default) (WP-M1-13).
- The browser policy at the gateway: the content security policy and security headers on every
  answer, and a body over 1 MB answered as problem JSON (WP-M1-14).
- Request limits in every service: 1 MB bodies, JSON only (415), at most 32 levels of nesting,
  and a check that every request string and list is bounded (WP-M1-14).
- A sanitiser of user-produced HTML and Markdown, with one allow-list for the API and the
  browser (`packages/sanitiser`) (WP-M1-14).
- The outgoing-connection guard, a lint that keeps network clients behind it, and
  `GET`/`PUT /admin/network` for the allowed destinations (WP-M1-14).
- Operators: `DL_EGRESS_ALLOW` lists allowed outgoing destinations; `DL_CSP_REPORT_ONLY`, for
  development only, reports the content security policy instead of enforcing it. The
  `Referrer-Policy` is now `same-origin` (WP-M1-14).
- The design system package `packages/ui`: colour, type, spacing and density tokens in a light
  and a dark theme meeting WCAG 2.2 AA contrast, bundled Inter and JetBrains Mono fonts, the
  icon table, and the components of design-system.md (except the data grid and charts), each
  operable by keyboard. A gallery shows them in every state; `just test-visual` checks it in
  Chromium (accessibility, focus, themes, screenshots). A literal colour or size in `apps/web`
  styles fails the lint (WP-M1-15).
- The web application's shell, served by the gateway: side bar with the user's workspaces, top
  bar with search, help, notifications and the user menu, a drawer under 768 px, the addresses
  of the URL scheme, sign-in that comes back to the address asked for, re-authentication and
  expiry notices, English and French with the user's regional format, theme and density,
  keyboard shortcuts with their help panel, and the shared loading, error, not-found and offline
  states. The build fails on a missing, unused or unknown translation key and on visible text
  written outside the translation files (WP-M1-16).
- `just test-e2e` installs a stack, runs the end-to-end stories in the pinned Playwright image
  and removes the stack; `tests/e2e/README.md` says how to run one story (WP-M1-16).
- Documents in the API: `POST /documents` creates a catalogue object and an empty document of a
  kind the document core knows (none in the production build yet, so it answers 422),
  `GET /documents/{id}/content?version=draft` reads the draft with the stored updates, and
  `POST /documents/{id}/token` issues the five-minute token for the sync channel, `write` for an
  editor and `read` for a viewer. The API service publishes the keys that verify those tokens,
  tells the sync service within 5 seconds when a connected user loses access, and writes the
  sync service's refusals to the audit log as `document.token_refused` (WP-M1-37).
- Operators: the PostgreSQL role `datalab_sync` is created at install for the sync service; an
  existing installation creates it before upgrading (WP-M1-37).
