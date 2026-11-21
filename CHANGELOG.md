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
