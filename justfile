# SPDX-License-Identifier: AGPL-3.0-or-later
# Commands of docs/06-quality/ci-cd.md, "Commands". Prerequisites: just, uv, rustup, git, curl
# and a C compiler (CONTRIBUTING.md).

set shell := ["bash", "-euo", "pipefail", "-c"]

# Node.js, pnpm and the pinned command-line tools are installed into .toolchains by `just setup`.
export PATH := justfile_directory() / ".toolchains/bin" + ":" + justfile_directory() / ".toolchains/node/bin" + ":" + env("PATH")

portable_crates := "-p dl-expr -p dl-sheet -p dl-doc"
results := "target/test-results"
coverage_dir := "target/coverage"
# Branch coverage of Rust is only measured by a nightly compiler; this pinned one is used for the
# coverage measurement alone (test-strategy.md, "Coverage"). Builds and tests use the stable pin.
coverage_toolchain := `cat tools/setup/rust-coverage-toolchain`
# The Playwright image of the browser tests: its version matches @playwright/test in packages/ui.
playwright_image := "mcr.microsoft.com/playwright:v1.65.0-noble@sha256:9beb546099e11f52d62e505537914870e01a67e0e6b00ae41da4775324e73dbe"

# List the commands
default:
    @just --list

# Install the pinned toolchains and the dependencies from the lock files
setup:
    rustup toolchain install
    rustup toolchain install {{ coverage_toolchain }} --profile minimal --component llvm-tools
    uv python install
    uv sync --all-packages --locked
    tools/setup/install-node.sh
    python3 tools/setup/install_binaries.py
    pnpm install --frozen-lockfile
    cargo fetch --locked
    just bindings

# Build the bindings of the Rust core (#155): the Python extension `datalab_core` into .venv,
# rebuilt by uv when its sources change, and the WebAssembly module into target/core-wasm/pkg
bindings:
    uv sync --all-packages --locked
    wasm-pack --quiet build packages/core-wasm/crate --target web --release --no-pack --out-dir {{ justfile_directory() }}/target/core-wasm/pkg --out-name core -- --locked --features scratch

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

# Linters, type checkers, module boundaries, translations, specification, and their negative tests
lint: lint-python lint-typescript lint-rust lint-repository lint-translations spec lint-selftest

lint-python: bindings
    uv run --locked ruff check .
    uv run --locked mypy
    uv run --locked python tools/lint/python_boundaries.py
    uv run --locked python tools/lint/sql_strings.py
    uv run --locked python tools/lint/network_clients.py

lint-typescript: bindings
    pnpm exec eslint --max-warnings 0 .
    pnpm --recursive run typecheck
    pnpm exec tsc --project tests/e2e/tsconfig.json
    uv run --locked python tools/lint/style_literals.py

lint-rust:
    cargo clippy --workspace --all-targets --locked -- -D warnings
    cargo check --locked --target wasm32-unknown-unknown {{ portable_crates }}
    uv run --locked python tools/lint/rust_boundaries.py

# SPDX lines and the pipeline security rules of the workflow files
lint-repository:
    uv run --locked python tools/lint/spdx_check.py
    uv run --locked python tools/ci/check_workflows.py
    actionlint

# English and French translation files define the same keys
lint-translations:
    uv run --locked python tools/lint/translations.py

lint-selftest:
    uv run --locked python tools/lint/selftest.py

# Specification checks: links, identifiers, Mermaid diagrams, decision records
spec:
    uv run --locked python tools/spec_check.py

# Unit, property, component and contract tests; results go to target/test-results
test: bindings
    uv run --locked python tools/lint/skipped_tests.py
    mkdir -p {{ results }}
    uv run --locked pytest --junitxml={{ results }}/python.xml
    pnpm exec vitest run --reporter=default --reporter=junit --outputFile.junit={{ results }}/typescript.xml
    cargo test --workspace --locked 2>&1 | tee {{ results }}/rust.txt

# The long run of the property and fuzz tests of the expression language: PROPTEST_CASES sets the
# budget (a change runs the fixed one inside `just test`)
test-fuzz cases="200000":
    PROPTEST_CASES={{ cases }} cargo test -p dl-expr --release --locked --test fuzz --test properties

# Integration, security and operations suites; the last two install the stack (Docker needed)
test-integration:
    mkdir -p {{ results }}
    uv run --locked python tools/ci/run_suite.py {{ results }}/python-integration.xml tests/integration tests/security tests/operations

# The sandbox escape suite (WP-M1-44): the 13 checks of the hardening checklist from inside real
# sandboxes, and the reach of a sandbox on the installed stack (Docker needed). Development mode
# (runc) with the launcher's warning; DL_ESCAPE_RUNTIME=gvisor runs it with runsc and fails when
# runsc is missing. It also runs inside `test-integration`, which holds all of tests/security.
test-sandbox-escape:
    mkdir -p {{ results }}
    uv run --locked python tools/ci/run_suite.py {{ results }}/python-escape.xml tests/security/test_sandbox_escape.py tests/security/test_sandbox_escape_stack.py

# End-to-end tests, all or one user story (US-001 …), on a stack installed for them and removed
# afterwards (DL_E2E_KEEP=1 keeps it for the next run); tests/e2e/README.md
test-e2e story="":
    #!/usr/bin/env bash
    set -uo pipefail
    uv run --locked python tests/e2e/stack.py up || exit 1
    docker run --rm --network host --ipc host --user "$(id -u):$(id -g)" -e HOME=/tmp -e CI \
        -v "$PWD":/work -w /work {{ playwright_image }} \
        node node_modules/@playwright/test/cli.js test --config tests/e2e/playwright.config.ts {{ story }}
    status=$?
    if [ -z "${DL_E2E_KEEP:-}" ]; then uv run --locked python tests/e2e/stack.py down; fi
    exit $status

# The components gallery in Chromium: accessibility with contrast, keyboard, themes and screenshots
# (WP-M1-15), in the pinned Playwright image so that every machine renders the same pixels.
# `just test-visual --update-snapshots` renews the reference images.
test-visual *args:
    docker run --rm --network host --ipc host --user "$(id -u):$(id -g)" -e HOME=/tmp -e CI \
        -v "$PWD":/work -w /work/packages/ui {{ playwright_image }} \
        node node_modules/@playwright/test/cli.js test {{ args }}

# Line and branch coverage of the three languages against test-strategy.md, compared to BASELINE
coverage baseline="":
    mkdir -p {{ coverage_dir }}
    uv run --locked pytest --quiet --cov --cov-report=json:{{ coverage_dir }}/python.json services packages/client-python tests/integration tests/operations tests/security
    pnpm exec vitest run --coverage
    cargo +{{ coverage_toolchain }} llvm-cov --workspace --locked --branch --json --summary-only --output-path {{ coverage_dir }}/rust.json
    uv run --locked python tools/coverage_check.py {{ coverage_dir }} {{ baseline }}

# Requirement coverage report from the last test runs (requirements-coverage.md); WP also requires
# the requirements of that work package
coverage-requirements wp="":
    uv run --locked python tools/reqcov.py {{ if wp == "" { "" } else { "--work-package " + wp } }}

# Regenerate derived files (OpenAPI, TypeScript client, schema-derived files)
generate:
    uv run --locked python tools/generate_openapi.py packages/api-client/openapi.json
    pnpm --filter @datalab/api-client exec openapi-typescript openapi.json --default-non-nullable false --output src/schema.ts
    uv run --locked python tools/generate_openapi.py --licence-header packages/api-client/src/schema.ts
    uv run --locked python tools/generate_sanitiser_rules.py packages/sanitiser/src/rules.ts
    uv run --locked python tools/generate_ui_tokens.py packages/ui/src
    pnpm exec prettier --log-level warn --write packages/api-client/openapi.json packages/api-client/src/schema.ts packages/sanitiser/src/rules.ts packages/ui/src/tokens.ts packages/ui/src/tokens.css packages/ui/src/fonts.css
    uv run --locked python tools/generate_gateway_problems.py images/gateway/problems.caddy

# Derived files that `just generate` writes; each generator adds its outputs here.
generated := "packages/api-client/openapi.json packages/api-client/src/schema.ts images/gateway/problems.caddy packages/sanitiser/src/rules.ts packages/ui/src/tokens.ts packages/ui/src/tokens.css packages/ui/src/fonts.css"

# Fail when a derived file differs from a fresh generation
generate-check: generate
    @if [ -z "{{ generated }}" ]; then echo "No generated file yet."; else git diff --exit-code -- {{ generated }} && test -z "$(git status --porcelain --untracked-files=all -- {{ generated }})"; fi

# Licence check of every dependency against the allow-list
licences:
    uv run --locked python tools/licence_check.py

# Known-vulnerability check of the dependencies
audit-deps:
    uv run --locked python tools/audit_deps.py

# Secret scan of the history, or of a range such as origin/main..HEAD
secrets range="":
    gitleaks git --redact --no-banner --config .gitleaks.toml {{ if range == "" { "" } else { "--log-opts=" + range } }} .

# Linters with security rules (Python, TypeScript); Rust relies on clippy and forbidden unsafe
static-analysis:
    uv run --locked ruff check --select S .
    pnpm exec eslint --config eslint.security.config.js --max-warnings 0 .

# Build the packages
build:
    # The wheels are built from source: from its sdist, a package of the Cargo workspace would see a different workspace and refuse to change Cargo.lock
    uv build --all-packages --sdist --wheel --out-dir dist/python
    cargo build --workspace --locked
    DATALAB_ENV_FILE=datalab.env.example docker compose --file deploy/compose/compose.yaml build --quiet

# Start the development stack
dev:
    @echo "Nothing to do yet: no service exists."

# Everything a pull request must pass locally
check: fmt-check lint test generate-check licences
