#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Installs the Node.js version of .node-version into .toolchains/node, checked against the
# checksums committed in node.sha256, then the pnpm version of package.json "packageManager".
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
version="$(tr -d '[:space:]' < "$root/.node-version")"
case "$(uname -m)" in
  x86_64) arch=x64 ;;
  aarch64 | arm64) arch=arm64 ;;
  *) echo "install-node: unsupported architecture $(uname -m)" >&2; exit 1 ;;
esac
archive="node-v$version-linux-$arch.tar.xz"
target="$root/.toolchains/node"

if [[ "$("$target/bin/node" --version 2>/dev/null)" != "v$version" ]]; then
  expected="$(grep -E "  $archive\$" "$root/tools/setup/node.sha256" | cut -d' ' -f1)"
  if [[ -z "$expected" ]]; then
    echo "install-node: no committed checksum for $archive in tools/setup/node.sha256" >&2
    exit 1
  fi
  work="$(mktemp -d)"
  trap 'rm -rf "$work"' EXIT
  curl --proto '=https' --tlsv1.2 -fsSL "https://nodejs.org/dist/v$version/$archive" -o "$work/$archive"
  echo "$expected  $work/$archive" | sha256sum --check --quiet
  rm -rf "$target"
  mkdir -p "$target"
  tar -xJf "$work/$archive" -C "$target" --strip-components=1
fi

pnpm_version="$(sed -nE 's/.*"packageManager": "pnpm@([^"]+)".*/\1/p' "$root/package.json")"
if [[ "$("$target/bin/pnpm" --version 2>/dev/null)" != "$pnpm_version" ]]; then
  PATH="$target/bin:$PATH" npm install --global --no-fund --no-audit "pnpm@$pnpm_version"
fi
echo "Node.js $("$target/bin/node" --version), pnpm $("$target/bin/pnpm" --version)"
