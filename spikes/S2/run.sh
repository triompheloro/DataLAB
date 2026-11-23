#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Spike S2 (WP-S2): every measure of the report, from a clean checkout. Needs cargo, node, npm,
# python3 and docker (the Playwright image of the repository's justfile). Fixed seed 2;
# 100,000 rows x 50 columns = 5,000,000 cells.
set -euo pipefail
cd "$(dirname "$0")"
here="$PWD"
root="$(cd ../.. && pwd)"
mkdir -p results

(cd rust && cargo build --release --locked)
measure=rust/target/release/s2-measure
for structure in ops blocks map; do
  "$measure" "$structure" 100000 50 2 > "results/rust-$structure.json"
done
"$measure" export 100000 50 2 rust/target/data
for structure in load-map load-blocks load-ops; do
  "$measure" "$structure" 0 0 0 rust/target/data > "results/rust-$structure.json"
done

(cd web && npm ci --ignore-scripts --no-audit --no-fund)
python3 -m http.server 8642 --bind 127.0.0.1 --directory "$here" > /dev/null 2>&1 &
server=$!
trap 'kill $server' EXIT
sleep 1
core="$(ls -d "$root"/node_modules/.pnpm/playwright-core@1.65.0/node_modules/playwright-core)"
image="$(grep -o 'mcr.microsoft.com/playwright:[^"]*' "$root/justfile" | head -1)"
docker run --rm --ipc=host --network=host -v "$root:$root" -v "$(readlink -f "$root/node_modules")/..:$(readlink -f "$root/node_modules")/.." \
  -w "$here/web" -e PLAYWRIGHT_CORE="$core" -e S2_BASE=http://127.0.0.1:8642 "$image" \
  node browser.mjs > results/browser.json
node web/relay.mjs http://127.0.0.1:8642/rust/target/data blocks 10 20 5 > results/relay-blocks-10.json
node web/relay.mjs http://127.0.0.1:8642/rust/target/data map 3 20 5 > results/relay-map-3.json
