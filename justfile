# SPDX-License-Identifier: AGPL-3.0-or-later
# Commands of docs/06-quality/ci-cd.md, "Commands". Prerequisites: just, uv, rustup, git, curl
# and a C compiler (CONTRIBUTING.md).

set shell := ["bash", "-euo", "pipefail", "-c"]

# Node.js and pnpm are installed into the repository by `just setup` (tools/setup/install-node.sh).
export PATH := justfile_directory() / ".toolchains/node/bin" + ":" + env("PATH")

portable_crates := "-p dl-expr -p dl-sheet -p dl-doc"

# List the commands
default:
    @just --list

# Install the pinned toolchains and the dependencies from the lock files
setup:
    rustup toolchain install
    uv python install
    uv sync --all-packages --locked
    tools/setup/install-node.sh
    pnpm install --frozen-lockfile
    cargo fetch --locked

# Format all code
fmt:
    uv run --locked ruff check --select I --fix --quiet .
    uv run --locked ruff format .
    pnpm exec prettier --write --log-level warn .
    cargo fmt --all

# Check formatting without changing files
fmt-check:
    uv run --locked ruff format --check .
    pnpm exec prettier --check .
    cargo fmt --all --check

# Linters, type checkers, module boundaries, SPDX lines, and the negative tests of all of them
lint: lint-python lint-typescript lint-rust lint-repository lint-selftest

lint-python:
    uv run --locked ruff check .
    uv run --locked mypy
    uv run --locked python tools/lint/python_boundaries.py

lint-typescript:
    pnpm exec eslint --max-warnings 0 .
    pnpm --recursive run typecheck

lint-rust:
    cargo clippy --workspace --all-targets --locked -- -D warnings
    cargo check --locked --target wasm32-unknown-unknown {{ portable_crates }}
    uv run --locked python tools/lint/rust_boundaries.py

lint-repository:
    uv run --locked python tools/lint/spdx_check.py

lint-selftest:
    uv run --locked python tools/lint/selftest.py

# Unit tests of the three languages
test:
    uv run --locked pytest
    pnpm exec vitest run
    cargo test --workspace --locked

# Build the packages
build:
    uv build --all-packages --out-dir dist/python
    cargo build --workspace --locked
    @echo "Web application and container images: nothing to build yet."

# Start the development stack
dev:
    @echo "Nothing to do yet: no service exists."

# Everything a pull request must pass locally
check: fmt-check lint test
