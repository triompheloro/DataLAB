#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Applies the branch protection of .github/rulesets/main.json to the repository (ci-cd.md,
# "Main branch protection"). Run by the project owner with `gh` signed in as an administrator:
#   tools/ci/apply-ruleset.sh [OWNER/REPO]
# Creates the ruleset named "main", or replaces it if it exists. Changes to the file are reviewed
# like code; the repository settings are never edited by hand.
set -euo pipefail

repo="${1:-$(gh repo view --json nameWithOwner --jq .nameWithOwner)}"
file="$(dirname "${BASH_SOURCE[0]}")/../../.github/rulesets/main.json"
existing="$(gh api "repos/$repo/rulesets" --jq '.[] | select(.name == "main") | .id')"
if [[ -n "$existing" ]]; then
  gh api --method PUT "repos/$repo/rulesets/$existing" --input "$file" > /dev/null
  echo "Ruleset main updated on $repo."
else
  gh api --method POST "repos/$repo/rulesets" --input "$file" > /dev/null
  echo "Ruleset main created on $repo."
fi
