# Contributing to DataLab

The full rules are in [docs/06-quality](docs/06-quality/), above all
[contributing.md](docs/06-quality/contributing.md) and
[definition-of-done.md](docs/06-quality/definition-of-done.md). This page is the short version.

## Set up

Linux (x86-64 or ARM64) is the development platform. Install these yourself:

- `git`, `curl`, `bash` and a C compiler (`cc`);
- [`just`](https://just.systems) (tested with 1.59);
- [`uv`](https://docs.astral.sh/uv/) (the exact version is pinned in `pyproject.toml`);
- [`rustup`](https://rustup.rs).

Then run `just setup`. It installs the pinned toolchains, each recorded in one place:

| Toolchain | Version file |
|---|---|
| Python | `.python-version` |
| Rust | `rust-toolchain.toml` |
| Node.js | `.node-version`, installed into `.toolchains/` with a committed checksum |
| pnpm | `packageManager` in `package.json` |
| uv | `required-version` in `pyproject.toml` |

## Work

1. A change of behaviour starts with an issue. A change to requirements starts with a change to
   the specification.
2. Work on a branch: `wp/<work-package>-<short-name>`, `fix/<issue>-<short-name>` or `docs/…`.
3. Run `just fmt`, then `just check` until it passes. `just --list` shows every command.
4. Commit with [Conventional Commits](https://www.conventionalcommits.org) and sign off each commit
   (`git commit --signoff`). The sign-off is the
   [Developer Certificate of Origin](https://developercertificate.org): you certify that you have the
   right to submit the work under the project licence. There is no contributor licence agreement.
5. Work written with AI assistance carries a `Co-Authored-By` line naming the assistant. The person
   who submits it is responsible for it and has read it.
6. Open a pull request that ticks the work-package checklist of the definition of done.

Every source file starts with the line `SPDX-License-Identifier: AGPL-3.0-or-later` in a comment.
A new dependency needs a reason in the pull request and a licence on the allow-list in
`tools/licence-allow-list.txt`.

## Continuous integration

Every pull request runs the three stages of [ci-cd.md](docs/06-quality/ci-cd.md) from
`.github/workflows/pull-request.yml`; each job calls a `just` command, so a failure can be
reproduced locally. The protection of `main` (required checks, squash merge, code-owner review) is
kept in `.github/rulesets/main.json`. The project owner applies it, after any reviewed change to
that file, with `tools/ci/apply-ruleset.sh` and `gh` signed in as an administrator.

## Conduct and security

Contributors follow the [code of conduct](CODE_OF_CONDUCT.md). Report vulnerabilities privately as
[SECURITY.md](SECURITY.md) describes, never in a public issue.
